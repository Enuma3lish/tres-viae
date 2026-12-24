from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock

import pytest
from conftest import bar
from fastmcp.exceptions import ToolError
from pydantic import ValidationError

from tres_viae.calibration import TAIPEI, Ledger
from tres_viae.continuity import calendar_periods
from tres_viae.gemini import Gemini
from tres_viae.market import exchange_zone
from tres_viae.models import Analysis
from tres_viae.research import analyze


@pytest.fixture
def simulate(market, gemini):
    def run(day, rows=(), *, text="today", trends=(86, 86, 86), ticker="2330.TW", hour=13):
        now = datetime.fromisoformat(day).replace(hour=hour, tzinfo=exchange_zone(ticker))
        market.price.return_value.quoted_at = now
        market.price.return_value.symbol = market.history.return_value.symbol = ticker
        output = gemini.research.return_value
        output.daily_conclusion = text
        output.weekly_conclusion = "weekly " + day
        output.monthly_conclusion = "monthly " + day
        # With equal weights and 100% completeness, trends 84/85/86 straddle 90.
        for scenario in output.scenarios:
            scenario.fundamentals = 85
            scenario.trend = dict(zip((7, 30, 90), trends, strict=True))[scenario.days]
        previous = max(
            (r for r in rows if r.symbol == ticker and r.created_at.date() < now.date()),
            key=lambda r: (r.created_at, r.id),
            default=None,
        )
        context = Ledger(list(rows), [], [], [], gemini.model, now).context(ticker)
        item = analyze(
            market, gemini, ticker, "中性", now=now, previous=previous, calibration=context
        )
        return item, gemini.research.call_args.args[0]

    return run


@pytest.mark.parametrize("trend,admitted", [(84, False), (85, False), (86, True)])
@pytest.mark.parametrize("level", [0, 1, 2])
def test_threshold_is_strict_at_each_level(simulate, level, trend, admitted):
    trends = [86, 86, 86]
    trends[level] = trend
    sunday, _ = simulate("2026-05-31", text="Sunday thesis", trends=trends)
    monday, prompt = simulate("2026-06-01", [sunday])
    assert [
        bool(prompt[key]) for key in ("previous_conclusion", "previous_week", "previous_month")
    ] == [admitted or level > 0, admitted or level > 1, admitted]
    if not admitted and level == 0:
        assert "Sunday thesis" not in str(prompt) and sunday.next_check not in str(prompt)
    assert monday.previous_analysis_id == sunday.id
    assert all(f.confidence_change is not None for f in monday.forecasts)
    assert "confidence_index" not in str(prompt) and str(sunday.id) not in str(prompt)


def test_joint_rollover_reuses_closed_periods_and_keeps_verified_feedback(simulate, gemini):
    older, _ = simulate("2026-05-21", text="first-week-source")
    first, _ = simulate("2026-05-25", [older], text="qualified")
    superseded, _ = simulate("2026-05-28", text="superseded", hour=10)
    final, _ = simulate("2026-05-28", text="below", trends=(85, 86, 86))
    close, _ = simulate("2026-05-29", text="Friday", trends=(86, 94, 91))
    rows = [close, superseded, older, first, final]
    gemini.reset_mock()
    monday, prompt = simulate("2026-06-01", rows)
    gemini.research.assert_called_once()
    assert prompt["previous_conclusion"] is None
    assert prompt["previous_week"] == {
        "start": "2026-05-25",
        "end": "2026-05-31",
        "summarize": {"2026-05-25": "qualified", "2026-05-29": "Friday"},
    }
    assert prompt["previous_month"]["summarize"] == {
        "2026-05-24": "weekly 2026-05-25",
        "2026-05-31": {"from_this_week": True},
    }
    assert "first-week-source" not in str(prompt)
    assert [row["days"] for row in prompt["verified_feedback"]] == [7, 30, 90]
    week, month = [f.period_conclusion for f in monday.forecasts[1:]]
    assert week.confidence_index == 93 and month.confidence_index == 92
    assert week.score_analysis_id == month.score_analysis_id == close.id
    assert month.source_dates == [date(2026, 5, 24), date(2026, 5, 31)]
    rows.append(Analysis.model_validate_json(monday.model_dump_json()))
    for day in ("2026-06-01", "2026-06-02"):
        again, prompt = simulate(day, rows, hour=15)
        assert prompt["previous_week"]["summary"] == week.summary
        assert prompt["previous_month"]["summary"] == month.summary
        assert "summarize" not in str(prompt)
        assert [f.period_conclusion for f in again.forecasts[1:]] == [week, month]
    later, prompt = simulate("2026-06-08", rows)
    assert prompt["previous_week"]["start"] == "2026-06-01"
    assert later.forecasts[2].period_conclusion == month
    dormant, prompt = simulate("2026-09-01", rows)
    assert not any(f.period_conclusion for f in dormant.forecasts)
    assert not prompt["previous_conclusion"] and not prompt["previous_month"]


def test_period_uses_final_valid_score_not_best_or_first(simulate):
    early, _ = simulate("2026-05-26", trends=(86, 95, 95))
    late, _ = simulate("2026-05-29", trends=(84, 85, 85))
    _, prompt = simulate("2026-06-01", [late, early])
    assert prompt["previous_week"] is None and prompt["previous_month"] is None


def test_month_excludes_low_weeks_and_week_straddling_month_end(simulate):
    low, _ = simulate("2026-09-18", trends=(86, 85, 99))
    later, _ = simulate("2026-09-21", [low])
    week, _ = simulate("2026-09-28", [low, later])
    last, _ = simulate("2026-09-30", trends=(86, 86, 97))
    rows = [low, later, week, last]
    october, prompt = simulate("2026-10-01", rows)
    assert prompt["previous_month"]["summarize"] == {"2026-09-27": "weekly 2026-09-28"}
    assert october.forecasts[2].period_conclusion.score_analysis_id == last.id
    _, next_week = simulate("2026-10-05", [*rows, october])
    assert next_week["previous_week"]["start"] == "2026-09-28"
    assert next_week["previous_month"]["summary"] == "monthly 2026-10-01"


def test_exchange_time_split_and_currency_guards(simulate, market):
    us, _ = simulate("2026-05-31", ticker="AAPL")
    history = market.history.return_value
    monday = datetime(2026, 6, 1, 4, tzinfo=UTC)
    assert not calendar_periods([us], monday - timedelta(minutes=1), history)
    assert set(calendar_periods([us], monday, history)) == {30, 90}
    history.currency = "USD"
    assert not calendar_periods([us], monday, history)
    history.currency = us.currency
    history.candles.append(bar(date(2026, 6, 1), split=2))
    assert not calendar_periods([us], monday, history)
    history.candles.clear()
    history.symbol = "MSFT"
    assert not calendar_periods([us], monday, history)


def test_calendar_sources_and_saved_dates_checked(simulate, market):
    source, _ = simulate("2026-05-31")
    record, _ = simulate("2026-06-01", [source])
    raw = record.model_dump()
    raw["forecasts"][1]["period_conclusion"]["end"] = date(2026, 6, 1)
    with pytest.raises(ValidationError):
        Analysis.model_validate(raw)
    record.forecasts[1].period_conclusion.confidence_index = 99
    assert not calendar_periods(
        [source, record], datetime(2026, 6, 2, tzinfo=TAIPEI), market.history.return_value
    )
    pending = calendar_periods(
        [source], datetime(2026, 6, 1, tzinfo=TAIPEI), market.history.return_value
    )
    with pytest.raises(ToolError, match="omitted"):
        pending[30].finish(None)


def test_gemini_requests_only_missing_summaries(gemini, monkeypatch):
    client = Gemini()
    generate = Mock(return_value=Mock(text=gemini.research.return_value.model_dump_json()))
    monkeypatch.setattr(client, "_generate", generate)
    client.research({"previous_week": {"summary": "saved"}})
    schema = generate.call_args.kwargs["response_json_schema"]
    assert "weekly_conclusion" not in schema["properties"]
    assert "monthly_conclusion" not in schema["properties"]
    pending = {"summarize": {"2026-05-31": "source"}}
    client.research({"previous_week": pending, "previous_month": pending})
    schema = generate.call_args.kwargs["response_json_schema"]
    assert schema["required"][:2] == ["weekly_conclusion", "monthly_conclusion"]
    assert generate.call_count == 2
