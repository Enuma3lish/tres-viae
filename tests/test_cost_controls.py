from unittest.mock import MagicMock

import pytest
from fastmcp.exceptions import ToolError

from tres_viae.gemini import Gemini


def test_gemini_limits_apply_across_tools_even_on_failure(monkeypatch):
    monkeypatch.delenv("TRES_VIAE_GCLOUD_ACCOUNT", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    client = MagicMock()
    monkeypatch.setattr("tres_viae.gemini.genai.Client", client)
    generate = client.return_value.__enter__.return_value.models.generate_content
    generate.side_effect = TimeoutError
    now = 0
    monkeypatch.setattr("tres_viae.gemini.monotonic", lambda: now)
    gemini = Gemini()
    for minute in range(4):
        now = minute * 60
        for _ in range(5):
            with pytest.raises(ToolError, match="request failed"):
                gemini.search("AAPL", "news")
        now += 59
        with pytest.raises(ToolError, match="limit reached"):
            gemini.research({})
    now = 3599
    with pytest.raises(ToolError, match="limit reached"):
        gemini.search("AAPL", "macro")
    assert generate.call_count == 20
    assert generate.call_args.kwargs["config"].max_output_tokens == 4096
    assert client.call_args.kwargs["http_options"].retry_options.attempts == 1
    now = 3600
    with pytest.raises(ToolError, match="request failed"):
        gemini.research({})
    assert generate.call_count == 21
    assert generate.call_args.kwargs["config"].max_output_tokens == 8192
