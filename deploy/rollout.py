"""Deploy one immutable image to existing Cloud Run resources. Never edit their IAM."""

import json
import re
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path
from uuid import UUID

PROJECT = "tres-viae"
REGION = "asia-east1"
REPO = f"{REGION}-docker.pkg.dev/{PROJECT}/{PROJECT}/server"
TARGETS = {"jobs": "tres-viae-evaluate", "services": PROJECT}
RELEASE_PATHS = (
    "src/**",
    "tests/**",
    "deploy/**",
    ".github/workflows/**",
    ".github/actions/**",
    "Dockerfile",
    ".dockerignore",
    ".gcloudignore",
    ".python-version",
    ".env.example",
    "pyproject.toml",
    "uv.lock",
)


def affects_release(changes: bytes) -> bool:
    """Match the workflow's exact paths and recursive directory prefixes."""
    return any(
        fnmatchcase(path.decode(errors="surrogateescape"), pattern)
        for path in changes.split(b"\0")
        if path
        for pattern in RELEASE_PATHS
    )


def gcloud(*args):
    return subprocess.check_output(
        ["gcloud", *args, "--project", PROJECT, "--quiet"], text=True, timeout=210
    ).strip()


def inspect(kind):
    return json.loads(
        gcloud("run", kind, "describe", TARGETS[kind], "--region", REGION, "--format=json")
    )


def image_of(kind, data):
    spec = data["spec"]["template"]["spec"]
    if kind == "jobs":
        spec = spec["template"]["spec"]
    image = spec["containers"][0]["image"]
    if not re.fullmatch(re.escape(REPO) + r"@sha256:[0-9a-f]{64}", image):
        raise ValueError(f"Expected a pinned server image for {kind}")
    return image


def verified_image(kind):
    data = inspect(kind)
    status = data["status"]
    if not any(c["type"] == "Ready" and c["status"] == "True" for c in status["conditions"]):
        raise RuntimeError(f"{kind} not ready")
    spec = data["spec"]["template"]["spec"]
    if kind == "services":
        identity = PROJECT
        if data["metadata"]["annotations"].get("run.googleapis.com/invoker-iam-disabled") == "true":
            raise RuntimeError("IAM invoker check disabled")
        if status["latestReadyRevisionName"] != status["latestCreatedRevisionName"] or not any(
            t.get("percent") == 100
            and t.get("revisionName") == status["latestReadyRevisionName"]
            and t.get("latestRevision")
            for t in status["traffic"]
        ):
            raise RuntimeError("Expected 100% traffic on the latest ready revision")
    else:
        identity = "tres-viae-evaluator"
        spec = spec["template"]["spec"]
        container = spec["containers"][0]
        if container.get("args") != ["evaluate"] or any(
            "valueFrom" in e or e["name"] == "GEMINI_API_KEY" for e in container.get("env", [])
        ):
            raise RuntimeError("Unexpected evaluator configuration")
    if spec["serviceAccountName"] != f"{identity}@{PROJECT}.iam.gserviceaccount.com":
        raise RuntimeError(f"Unexpected identity for {kind}")
    return image_of(kind, data)


def update(kind, image):
    gcloud("run", kind, "update", TARGETS[kind], "--region", REGION, "--image", image)
    if verified_image(kind) != image:
        raise RuntimeError(f"Image mismatch on {kind}")


def rollout(image):
    previous = {k: verified_image(k) for k in TARGETS}
    attempted = []
    try:
        for kind in TARGETS:
            if previous[kind] == image:
                continue
            if verified_image(kind) != previous[kind]:
                raise RuntimeError(f"Concurrent change on {kind}")
            attempted.append(kind)
            update(kind, image)
        if any(verified_image(k) != image for k in TARGETS):
            raise RuntimeError("Final image verification failed")
    except Exception:
        for kind in reversed(attempted):
            try:
                # Even a failed update can change the spec. Never undo another release.
                live = image_of(kind, inspect(kind))
                if live == image:
                    update(kind, previous[kind])
                    print(f"Restored {kind} to {previous[kind]}", flush=True)
                elif live != previous[kind]:
                    print(f"Different deployment found on {kind}. Inspect manually.", flush=True)
            except Exception as exc:
                print(
                    f"Rollback failed for {kind}: {type(exc).__name__}. Inspect manually.",
                    flush=True,
                )
        raise


def main(revision, build_id):
    if not re.fullmatch("[0-9a-f]{40}", revision) or str(UUID(build_id)) != build_id:
        raise ValueError("Invalid revision or build identifier")
    head, ref = Path("main-ref").read_text().split()
    if ref != "refs/heads/main" or not re.fullmatch("[0-9a-f]{40}", head):
        raise ValueError("Missing main branch head")
    if head != revision:
        if affects_release(Path("main-changes").read_bytes()):
            print("Newer release inputs on main. Skipping this superseded version.")
            return
        print(f"Main advanced to {head} without changing release inputs. Continuing.")
    digest = gcloud(
        "artifacts",
        "docker",
        "images",
        "describe",
        f"{REPO}:{revision}-{build_id}",
        "--format=value(image_summary.digest)",
    )
    if not re.fullmatch("sha256:[0-9a-f]{64}", digest):
        raise RuntimeError("No image digest returned")
    rollout(f"{REPO}@{digest}")
    print(f"Verified {revision} on both targets at {digest}", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
