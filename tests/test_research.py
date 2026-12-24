from datetime import UTC, date, datetime

import pytest
from conftest import bar
from pydantic import ValidationError

from tres_viae.models import Research
from tres_viae.research import analyze, evaluate


@pytest.mark.parametrize("personality,expected", [("悲觀", 80), ("中性", 100), ("樂觀", 120)])
def test_personalities_and_weights(market, gemini, personality, expected):
    analysis = analyze(market, gemini, "2330.TW", personality)
    assert [f.days for f in analysis.forecasts] == [7, 30, 90]
    for forecast in analysis.forecasts:
        assert forecast.focus_price == expected
        assert forecast.confidence_index == 80
        assert forecast.completeness == 100
        assert (forecast.due_date - analysis.created_at.date()).days == forecast.days
    snapshot = gemini.research.call_args.args[0]
    assert snapshot["prices"]["sma20"] == 139.5
    assert snapshot["prices"]["sma60"] == 119.5
    assert snapshot["quote"]["currency"] == "TWD"
    assert snapshot["quote"]["quoted_at"]
    gemini.search.assert_not_called()


def test_incomplete_financials(market, gemini):
    market.financials.return_value["cash_flow"] = {}
    forecast = analyze(market, gemini, "2330.TW", "中性").forecasts[0]
    assert forecast.completeness == 83
    assert forecast.confidence_index == 74.33


@pytest.mark.parametrize(
    "invalid",
    [
        {"days": 7},
        {"base": 200},
        {"bull": float("inf")},
        {"bear": 0},
        {"trend": 101},
        {"fundamentals": -1},
    ],
)
def test_reject_unusable_model_forecasts(gemini, invalid):
    data = gemini.research.return_value.model_dump()
    data["scenarios"][0].update(invalid)
    with pytest.raises(ValidationError):
        Research.model_validate(data)


def test_evaluate_calendar_days_and_idempotency(market, analysis):
    assert [f.due_date for f in analysis.forecasts] == [
        date(2026, 1, 10),
        date(2026, 2, 2),
        date(2026, 4, 3),
    ]
    market.history.return_value.candles = [
        bar(date(2026, 1, 9)),
        bar(date(2026, 1, 12), 110),
        bar(date(2026, 2, 2), 130),
        bar(date(2026, 4, 3), 80),
    ]
    # Never score the current trading day's potentially incomplete candle.
    scores, skipped = evaluate(market, [analysis], set(), now=datetime(2026, 1, 12, 1, tzinfo=UTC))
    assert scores == [] and skipped[0]["reason"] == "awaiting_close"
    scores, skipped = evaluate(market, [analysis], set(), now=datetime(2026, 1, 12, 17, tzinfo=UTC))
    assert not skipped
    assert len(scores) == 1 and scores[0].trading_date == date(2026, 1, 12)
    assert scores[0].inside_range and scores[0].base_error_pct == 9.0909
    later = datetime(2026, 4, 5, tzinfo=UTC)
    scores, skipped = evaluate(market, [analysis], {(analysis.id, 7)}, now=later)
    assert [x.days for x in scores] == [30, 90]
    assert not scores[0].inside_range
    assert scores[1].inside_range
    assert scores[1].base_error_pct == 25 and scores[1].focus_error_pct == 50
    market.history.reset_mock()
    assert evaluate(market, [analysis], {(analysis.id, d) for d in (7, 30, 90)}, now=later) == (
        [],
        [],
    )
    market.history.assert_not_called()


def test_skip_split_or_unavailable_price(market, analysis):
    now = datetime(2026, 1, 20, tzinfo=UTC)
    market.history.return_value.candles = [bar(date(2026, 1, 12), 50, split=2)]
    scores, skipped = evaluate(market, [analysis], set(), now=now)
    assert scores == [] and skipped[0]["reason"] == "check_currency_or_split"
    market.history.side_effect = TimeoutError
    scores, skipped = evaluate(market, [analysis], set(), now=now)
    assert scores == [] and skipped[0]["reason"] == "history_unavailable"
