import asyncio
from datetime import UTC, datetime
from functools import partial
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from conftest import bar
from fastmcp import Client
from fastmcp.exceptions import ToolError
from google.genai import types

from tres_viae import server
from tres_viae.calibration import Ledger
from tres_viae.gemini import Gemini
from tres_viae.market import YahooMarket, symbol_for

TOOLS = {
    "get_stock_price",
    "get_stock_history",
    "get_company_profile",
    "get_financials",
    "get_stock_news",
    "get_macro_analysis",
    "analyze_stock",
    "manage_watchlist",
    "get_analysis_history",
    "evaluate_predictions",
}


def test_discovery_and_config_free_price(monkeypatch, market):
    monkeypatch.delenv("SPREADSHEET_ID", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(server, "market", market)

    async def exercise():
        async with Client(server.mcp) as client:
            assert {t.name for t in await client.list_tools()} == TOOLS
            result = await client.call_tool("get_stock_price", {"symbol": " 2330.tw "})
            assert result.structured_content["currency"] == "TWD"
            market.price.assert_called_once_with("2330.TW")
            for tool, args, hint in [
                ("get_stock_news", {"symbol": "AAPL"}, "GEMINI_API_KEY"),
                ("manage_watchlist", {}, "SPREADSHEET_ID"),
                ("manage_watchlist", {"action": "add"}, "symbol"),
                ("get_stock_price", {"symbol": "2330"}, "2330.TW"),
            ]:
                error = await client.call_tool(tool, args, raise_on_error=False)
                assert error.is_error and hint in error.content[0].text

    asyncio.run(exercise())


def test_mcp_analysis_and_save(monkeypatch, market, gemini):
    store = Mock()
    store.ledger.side_effect = lambda model, now: Ledger([], [], [], [], model, now)
    store.daily_rows.return_value = (None, None)
    store.save.side_effect = lambda analysis: setattr(
        store.daily_rows, "return_value", (analysis, None)
    )
    store.default_personality.return_value = "悲觀"

    sheets = MagicMock()
    sheets.return_value.__enter__.return_value = store
    monkeypatch.setattr(server, "Sheets", sheets)
    monkeypatch.setattr(server, "market", market)
    monkeypatch.setattr(server, "gemini", gemini)

    async def exercise():
        async with Client(server.mcp) as client:
            result = await client.call_tool("analyze_stock", {"symbol": "2330.tw"})
            initial = result.structured_content
            assert not initial["reused"]
            assert result.structured_content["forecasts"][0]["focus_price"] == 80
            store.save.assert_called_once()
            result = await client.call_tool(
                "analyze_stock", {"symbol": "2330.tw", "personality": "樂觀"}
            )
            assert result.structured_content["forecasts"][0]["focus_price"] == 120
            assert result.structured_content["reused"]
            assert result.structured_content["original_personality"] == "悲觀"
            assert result.structured_content["id"] == initial["id"]
            assert store.daily_rows.return_value[0].forecasts[0].focus_price == 80
            store.save.assert_called_once()
            gemini.research.assert_called_once()
            market.price.assert_called_once()
            forced = await client.call_tool(
                "analyze_stock", {"symbol": "2330.TW", "force_refresh": True, "personality": "中性"}
            )
            assert not forced.structured_content["reused"]
            assert forced.structured_content["id"] != initial["id"]
            assert gemini.research.call_count == 2
            store.default_personality.assert_called_once()

    asyncio.run(exercise())


def test_symbol_and_timestamp(monkeypatch):
    assert [symbol_for(s) for s in ["brk-b", "0050.tw", "6488.two"]] == [
        "BRK-B",
        "0050.TW",
        "6488.TWO",
    ]
    for value in ["=A1", "../a", "2330", "AAPL,MSFT"]:
        with pytest.raises(ToolError):
            symbol_for(value)
    yahoo = YahooMarket()
    monkeypatch.setattr(yahoo, "_load", lambda *a, **k: (None, {"regularMarketPrice": 99}))
    with pytest.raises(ToolError, match="timestamped"):
        yahoo.price("AAPL")


def test_gemini_grounding_and_research_separation(monkeypatch, gemini):
    provider = Gemini()
    generate = Mock(return_value=SimpleNamespace(text="ungrounded", candidates=[]))
    monkeypatch.setattr(provider, "_generate", generate)
    with pytest.raises(ToolError, match="grounding"):
        provider.search("AAPL", "news")
    meta = types.GroundingMetadata(
        grounding_chunks=[
            types.GroundingChunk(web={"uri": "https://example.org", "title": "Source"})
        ],
        search_entry_point=types.SearchEntryPoint(rendered_content="<test>"),
        web_search_queries=["query"],
    )
    generate.return_value = SimpleNamespace(
        text="Report", candidates=[SimpleNamespace(grounding_metadata=meta)]
    )
    result = provider.search("AAPL", "macro")
    assert generate.call_args.kwargs["tools"][0].google_search is not None
    assert result["text"] == "Report"
    assert result["grounding"]["search_entry_point"]["rendered_content"] == "<test>"
    assert "web_search_queries" not in result["grounding"]
    generate.return_value = SimpleNamespace(text=gemini.research.return_value.model_dump_json())
    assert provider.research({}) == gemini.research.return_value
    assert "tools" not in generate.call_args.kwargs
    generate.return_value = SimpleNamespace(text='{"scenarios": []}')
    with pytest.raises(ToolError, match="not saved"):
        provider.research({})


def test_scheduled_and_manual_evaluation_share_results(monkeypatch, market, analysis):
    monkeypatch.setattr(
        server, "evaluate", partial(server.evaluate, now=datetime(2026, 4, 10, tzinfo=UTC))
    )
    store = Mock()
    store.history.return_value = [analysis]
    store.ledger.side_effect = lambda model, now: Ledger([], [], [], [], model, now)
    completed = set()
    store.completed.side_effect = lambda: completed.copy()
    store.save_results.side_effect = lambda rows: completed.update(
        (row.analysis_id, row.days) for row in rows
    )
    sheets = MagicMock()
    sheets.return_value.__enter__.return_value = store
    monkeypatch.setattr(server, "Sheets", sheets)
    monkeypatch.setattr(server, "market", market)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    market.history.return_value.candles = [bar(f.due_date) for f in analysis.forecasts]

    async def exercise():
        async with Client(server.mcp) as client:
            result = await client.call_tool("evaluate_predictions", {"symbol": "2330.TW"})
            assert result.structured_content["evaluated"] == 3
            assert result.structured_content["results"][0]["days"] == 7

    asyncio.run(exercise())
    assert server.run_evaluation()["evaluated"] == 0
    store.save_results.assert_called_once()
