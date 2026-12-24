from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from fastmcp.exceptions import ToolError
from pydantic import ValidationError

from tres_viae import server
from tres_viae.calibration import Ledger
from tres_viae.models import Analysis
from tres_viae.research import analyze


def test_previous_context_is_bounded_and_confidence_is_recomputed(market, gemini):
    original = gemini.research.return_value.daily_conclusion
    weekly = next(s for s in gemini.research.return_value.scenarios if s.days == 7)
    weekly.fundamentals, weekly.trend = 95, 90
    analysis = analyze(market, gemini, "2330.TW", "樂觀", now=datetime(2026, 1, 2, 18, tzinfo=UTC))
    weekly.fundamentals = 80
    for row in gemini.research.return_value.scenarios:
        row.trend = {7: 54, 30: 60, 90: 75}[row.days]
    day2 = analyze(
        market,
        gemini,
        analysis.symbol,
        "悲觀",
        now=analysis.created_at + timedelta(days=1),
        previous=analysis,
    )
    assert day2.previous_analysis_id == analysis.id
    assert gemini.research.call_args.args[0]["previous_conclusion"] == {
        "date": analysis.created_at.date().isoformat(),
        "daily_conclusion": original,
        "next_check": analysis.next_check,
        "review_first": True,
    }
    assert [f.confidence_index for f in day2.forecasts] == [78, 80, 85]
    assert [f.confidence_change for f in day2.forecasts] == [-17, 0, 5]
    assert "7 日 78.00（-17.00）" in day2.daily_conclusion
    assert "90 日 85.00（+5.00）" in day2.daily_conclusion
    assert day2.forecasts[0].due_date == analysis.forecasts[0].due_date + timedelta(days=1)
    assert all(f.confidence_change is None for f in analysis.forecasts)
    day3 = analyze(
        market,
        gemini,
        analysis.symbol,
        "樂觀",
        now=analysis.created_at + timedelta(days=2),
        previous=day2,
    )
    assert day3.previous_analysis_id == day2.id
    assert gemini.research.call_args.args[0]["previous_conclusion"] == {
        "date": day2.created_at.date().isoformat(),
        "risks": day2.risks,
        "next_check": day2.next_check,
    }
    assert all(f.confidence_change == 0 for f in day3.forecasts)
    assert gemini.research.call_count == 3


@pytest.mark.parametrize("invalid", ["confidence", "conclusion", "missing_delta"])
def test_reject_conflicting_confidence(analysis, invalid):
    row = analysis.model_dump()
    if invalid == "confidence":
        row["forecasts"][0]["confidence_index"] = 55
    elif invalid == "missing_delta":
        row["previous_analysis_id"] = analysis.id
    else:
        row["daily_conclusion"] = "unverified"
    with pytest.raises(ValidationError):
        Analysis.model_validate(row)


@pytest.mark.parametrize(
    "reason", ["legacy", "old", "split", "currency", "ticker", "today", "future"]
)
def test_context_reset(reason, analysis, market, gemini):
    now = analysis.created_at + timedelta(days=1)
    if reason == "legacy":
        analysis.context_version = None
    elif reason == "old":
        now += timedelta(days=30)
    elif reason == "split":
        market.history.return_value.candles[-1].date = now.date()
        market.history.return_value.candles[-1].split = 2
    elif reason == "currency":
        analysis.currency = "USD"
    elif reason == "ticker":
        analysis.symbol = "AAPL"
    elif reason == "today":
        now = analysis.created_at
    else:
        now = analysis.created_at - timedelta(days=1)
    new = analyze(market, gemini, "2330.TW", "中性", now=now, previous=analysis)
    assert gemini.research.call_args.args[0]["previous_conclusion"] is None
    assert not new.previous_analysis_id and "重新建立基準" in new.change_summary
    assert all(f.confidence_change is None for f in new.forecasts)


@pytest.fixture
def daily_store(monkeypatch, market, gemini):
    sheets = MagicMock()
    store = sheets.return_value.__enter__.return_value
    store.ledger.side_effect = lambda model, now: Ledger([], [], [], [], model, now)
    monkeypatch.setattr(server, "Sheets", sheets)
    monkeypatch.setattr(server, "market", market)
    monkeypatch.setattr(server, "gemini", gemini)
    return store


def test_ambiguous_write_resolved_without_resubmission(daily_store, gemini):
    def ambiguous(analysis):
        daily_store.history.return_value = [analysis]
        raise ToolError("timeout")

    daily_store.daily_rows.return_value = (None, None)
    daily_store.save.side_effect = ambiguous
    view = server.daily_analysis("2330.TW", "悲觀")
    assert not view.reused
    daily_store.save.assert_called_once()
    gemini.research.assert_called_once()


def test_read_error_never_triggers_generation(daily_store, gemini):
    daily_store.daily_rows.side_effect = ToolError("outage")
    with pytest.raises(ToolError, match="outage"):
        server.daily_analysis("2330.TW", "悲觀")
    gemini.research.assert_not_called()
    daily_store.save.assert_not_called()


def test_competing_write_is_reused(daily_store, analysis):
    daily_store.daily_rows.side_effect = [(None, None), (analysis, None)]
    view = server.daily_analysis("2330.TW", "悲觀", now=analysis.created_at)
    assert view.id == analysis.id and view.reused
    daily_store.save.assert_not_called()
    assert daily_store.daily_rows.call_args.kwargs == {"recheck": True}


def test_cache_hit_does_not_read_calibration_or_contact_providers(
    daily_store, analysis, market, gemini
):
    daily_store.daily_rows.return_value = (analysis, None)
    gemini.reset_mock()
    market.reset_mock()
    now = analysis.created_at + timedelta(hours=1)
    view = server.daily_analysis(" 2330.tw ", "悲觀", now=now)
    assert view.reused and view.id == analysis.id
    assert view.quoted_at == analysis.quoted_at and view.price == analysis.price
    assert view.forecasts[0].focus_price == analysis.forecasts[0].bear
    assert analysis.forecasts[0].focus_price == analysis.forecasts[0].bull
    daily_store.daily_rows.assert_called_once_with("2330.TW", now, force_refresh=False)
    daily_store.ledger.assert_not_called()
    daily_store.save.assert_not_called()
    gemini.research.assert_not_called()
    assert not market.mock_calls


def test_force_refresh_uses_previous_day_once(daily_store, analysis, gemini):
    daily_store.daily_rows.return_value = (None, analysis)
    gemini.reset_mock()
    now = analysis.created_at + timedelta(days=1)
    view = server.daily_analysis(analysis.symbol, "中性", force_refresh=True, now=now)
    assert not view.reused and view.previous_analysis_id == analysis.id
    daily_store.daily_rows.assert_called_once_with(analysis.symbol, now, force_refresh=True)
    gemini.research.assert_called_once()
    daily_store.save.assert_called_once()


def test_us_day_boundary_respects_market_timezone(market, gemini):
    market.price.return_value.symbol = "AAPL"
    market.history.return_value.symbol = "AAPL"
    now = datetime(2026, 1, 3, 4, 59, tzinfo=UTC)
    old = analyze(market, gemini, "AAPL", "中性", now=now)
    new = analyze(market, gemini, "AAPL", "中性", now=now + timedelta(minutes=1), previous=old)
    assert (
        old.created_at.day == 2 and new.created_at.day == 3 and new.previous_analysis_id == old.id
    )
