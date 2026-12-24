import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from fastmcp.exceptions import ToolError
from google.genai import errors

from tres_viae import cli, local_google
from tres_viae.gemini import Gemini
from tres_viae.sheets import SCOPE, Sheets


@pytest.fixture
def local_account(monkeypatch):
    monkeypatch.setenv("TRES_VIAE_GCLOUD_ACCOUNT", "me@example.com")
    monkeypatch.setenv("TRES_VIAE_PROJECT_ID", "test-project")
    monkeypatch.setenv("SPREADSHEET_ID", "test-sheet")
    monkeypatch.setenv("GEMINI_SECRET_VERSION", "3")
    local_google.local_gemini_key.cache_clear()
    yield
    local_google.local_gemini_key.cache_clear()


def test_local_access_is_pinned_to_user_and_runtime(monkeypatch, local_account):
    run = Mock(return_value=SimpleNamespace(stdout="test-token\n"))
    monkeypatch.setattr(local_google.subprocess, "run", run)
    creds = Mock()
    monkeypatch.setattr(local_google.impersonated_credentials, "Credentials", creds)
    with Sheets():
        pass
    target = "tres-viae@test-project.iam.gserviceaccount.com"
    assert creds.call_args.kwargs["target_principal"] == target
    assert creds.call_args.kwargs["target_scopes"] == [SCOPE]
    assert creds.call_args.kwargs["source_credentials"].token == "test-token"
    run.return_value = SimpleNamespace(stdout="secret-value\n")
    monkeypatch.setenv("GEMINI_API_KEY", "unrelated-global-key")
    client = MagicMock()
    monkeypatch.setattr("tres_viae.gemini.genai.Client", client)
    client.return_value.__enter__.return_value.models.generate_content.return_value.text = "OK"
    Gemini().check_generation()
    Gemini().check_generation()
    assert client.call_args.kwargs["api_key"] == "secret-value"
    assert run.call_count == 2
    args = run.call_args.args[0]
    assert args[1:5] == ["secrets", "versions", "access", "3"]
    assert f"--impersonate-service-account={target}" in args
    for call in run.call_args_list:
        assert "--account=me@example.com" in call.args[0]
        assert "--project=test-project" in call.args[0]
        assert call.kwargs["capture_output"]


def test_no_fallback_or_secret_disclosure(monkeypatch, local_account):
    monkeypatch.setenv("GEMINI_API_KEY", "wrong-key")
    failure = subprocess.CalledProcessError(1, "gcloud", stderr="secret-text")
    monkeypatch.setattr(local_google.subprocess, "run", Mock(side_effect=failure))
    with pytest.raises(ToolError, match="gcloud") as error:
        Gemini().check_generation()
    assert "secret-text" not in str(error.value)


def test_prepay_error_is_actionable_and_redacted(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "runtime-key")
    client = MagicMock()
    monkeypatch.setattr("tres_viae.gemini.genai.Client", client)
    client.return_value.__enter__.return_value.models.generate_content.side_effect = (
        errors.ClientError(402, {"error": {"message": "do-not-expose"}})
    )
    with pytest.raises(ToolError, match="402.*prepaid") as error:
        Gemini().check_generation()
    assert "do-not-expose" not in str(error.value)
    assert client.call_args.kwargs["api_key"] == "runtime-key"


def test_check_command_never_writes(monkeypatch):
    sheets = MagicMock()
    store = sheets.return_value.__enter__.return_value
    model = Mock()
    monkeypatch.setattr(cli, "Sheets", sheets)
    monkeypatch.setattr(cli, "gemini", model)
    monkeypatch.setattr("sys.argv", ["tres-viae", "check-google"])
    cli.main()
    store.prepare.assert_called_once_with()
    store.default_personality.assert_called_once_with()
    store.save.assert_not_called()
    model.check_generation.assert_called_once_with()
