from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest

spec = spec_from_file_location("rollout", Path(__file__).parents[1] / "deploy" / "rollout.py")
release = module_from_spec(spec)
spec.loader.exec_module(release)

OLD = release.REPO + "@sha256:" + "0" * 64
NEW = release.REPO + "@sha256:" + "1" * 64


@pytest.fixture
def resources(monkeypatch):
    images = dict.fromkeys(release.TARGETS, OLD)
    events = []

    def inspect(kind):
        container = {"image": images[kind]}
        name = "tres-viae"
        if kind == "jobs":
            name = "tres-viae-evaluator"
            container["args"] = ["evaluate"]
        spec = {
            "serviceAccountName": name + "@tres-viae.iam.gserviceaccount.com",
            "containers": [container],
        }
        if kind == "jobs":
            spec = {"template": {"spec": spec}}
        return {
            "metadata": {"annotations": {}},
            "spec": {"template": {"spec": spec}},
            "status": {
                "conditions": [{"type": "Ready", "status": "True"}],
                "latestReadyRevisionName": "r1",
                "latestCreatedRevisionName": "r1",
                "traffic": [{"percent": 100, "revisionName": "r1", "latestRevision": True}],
            },
        }

    def command(*args):
        assert args == (
            "run",
            args[1],
            "update",
            release.TARGETS[args[1]],
            "--region",
            "asia-east1",
            "--image",
            args[-1],
        )
        images[args[1]] = args[-1]
        events.append((args[1], args[-1]))

    monkeypatch.setattr(release, "inspect", inspect)
    monkeypatch.setattr(release, "gcloud", command)
    return images, events


def test_pinned_image_is_applied_once(resources):
    images, events = resources
    release.rollout(NEW)
    release.rollout(NEW)
    assert set(images.values()) == {NEW}
    assert events == [("jobs", NEW), ("services", NEW)]


def test_failed_rollout_restores_both_images(resources, monkeypatch):
    images, events = resources
    original = release.gcloud

    def fail(*args):
        original(*args)
        if args[1] == "services" and args[-1] == NEW:
            raise RuntimeError("readiness failure")

    monkeypatch.setattr(release, "gcloud", fail)
    with pytest.raises(RuntimeError, match="readiness failure"):
        release.rollout(NEW)
    assert set(images.values()) == {OLD}
    assert events[-2:] == [("services", OLD), ("jobs", OLD)]


def test_refuse_public_service_before_any_change(resources, monkeypatch):
    _, events = resources
    inspect = release.inspect

    def public(kind):
        data = inspect(kind)
        data["metadata"]["annotations"]["run.googleapis.com/invoker-iam-disabled"] = "true"
        return data

    monkeypatch.setattr(release, "inspect", public)
    with pytest.raises(RuntimeError, match="IAM"):
        release.rollout(NEW)
    assert not events


def test_superseded_commit_never_deploys(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("main-ref").write_text("a" * 40 + "\trefs/heads/main\n")
    mock = Mock()
    monkeypatch.setattr(release, "gcloud", mock)
    release.main("b" * 40, str(uuid4()))
    mock.assert_not_called()
