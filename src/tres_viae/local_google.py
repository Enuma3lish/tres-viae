"""Opt-in local authentication using the project's gcloud login, without changing ADC."""

import os
import subprocess
from functools import lru_cache

from fastmcp.exceptions import ToolError
from google.auth import impersonated_credentials
from google.oauth2.credentials import Credentials


def _gcloud(account: str, project: str, *args: str) -> str:
    try:
        result = subprocess.run(
            ["gcloud", *args, f"--account={account}", f"--project={project}", "--quiet"],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        raise ToolError(
            "Check the local gcloud login, project and service account access."
        ) from None
    value = result.stdout.strip()
    if not value:
        raise ToolError("No credential returned by gcloud.")
    return value


def local_sheets_credentials(account: str, scope: str):
    project = os.getenv("TRES_VIAE_PROJECT_ID", "tres-viae")
    token = _gcloud(account, project, "auth", "print-access-token")
    return impersonated_credentials.Credentials(
        source_credentials=Credentials(token=token),
        target_principal=f"tres-viae@{project}.iam.gserviceaccount.com",
        target_scopes=[scope],
        lifetime=900,
    )


@lru_cache(maxsize=1)
def local_gemini_key(account: str, project: str, version: str) -> str:
    return _gcloud(
        account,
        project,
        "secrets",
        "versions",
        "access",
        version,
        "--secret=tres-viae-gemini",
        f"--impersonate-service-account=tres-viae@{project}.iam.gserviceaccount.com",
    )
