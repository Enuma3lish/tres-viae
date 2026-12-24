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
from tres_viae.sheets import conclusion_note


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
        # With equal weights and 100% completeness, trends 40/55/70/85 give 75/80/85/90.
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


@pytest.mark.parametrize("trend", [24, 25, 39, 40, 41, 54, 55, 56, 84, 85, 86])
def test_daily_limits_what_gemini_sees(simulate, trend):
    day, _ = simulate("2026-05-26", text="sensitive thesis", trends=(trend, 86, 86))
    tomorrow, prompt = simulate("2026-05-27", [day])
    prior = prompt["previous_conclusion"]
    note = conclusion_note(day)
    score = day.forecasts[0].confidence_index
    if score < 75:
        assert prior is None and day.next_check not in str(prompt)
        assert "未達隔日" in note
        assert ("（低）" if score < 70 else "（中等）") in note
    elif score < 80:
        assert "（中等）" in note
        assert prior == {"date": "2026-05-26", "risks": day.risks, "next_check": day.next_check}
        assert "隔日只檢驗風險" in note
    else:
        assert ("（極高）" if score >= 90 else "（高）") in note
        assert prior["daily_conclusion"] == "sensitive thesis"
        assert bool(prior.get("review_first")) == (score >= 90)
        assert ("優先檢驗" in note) == (score >= 90)
    if score < 80:
        assert "sensitive thesis" not in str(prompt)
    assert tomorrow.previous_analysis_id == day.id
    assert all(f.confidence_change is not None for f in tomorrow.forecasts)
    assert "confidence_index" not in str(prompt) and str(day.id) not in str(prompt)


@pytest.mark.parametrize("delta", [-1, 0, 1])
@pytest.mark.parametrize("level", [0, 1, 2])
def test_week_and_month_inclusive_limits(simulate, level, delta):
    a, _ = simulate("2026-05-20")
    b, _ = simulate("2026-05-21")
    monday, _ = simulate("2026-05-25", [a, b])
    trends = [55, 55, 70]
    trends[level] += delta
    sunday, _ = simulate("2026-05-31", trends=trends)
    result, prompt = simulate("2026-06-01", [a, b, monday, sunday])
    assert bool(prompt["previous_week"]) == (delta >= 0 or level == 2)
    assert bool(prompt["previous_month"]) == (delta >= 0)
    if delta == 0:
        assert result.forecasts[1].period_conclusion.confidence_index == 80
        assert result.forecasts[2].period_conclusion.confidence_index == 85
        assert Analysis.model_validate_json(result.model_dump_json()) == result
        raw = result.model_dump()
        raw["forecasts"][2]["period_conclusion"]["confidence_index"] = 84.99
        with pytest.raises(ValidationError):
            Analysis.model_validate(raw)


def test_single_source_and_refreshed_versions_do_not_make_a_period(simulate):
    a, _ = simulate("2026-05-31", hour=10)
    b, _ = simulate("2026-05-31")
    _, one_day = simulate("2026-06-01", [a, b])
    assert one_day["previous_week"] is None
    saturday, _ = simulate("2026-05-30")
    _, one_week = simulate("2026-06-01", [saturday, a, b])
    assert one_week["previous_week"] and one_week["previous_month"] is None


def test_legacy_single_source_note_is_readable_but_not_reused(simulate):
    a, _ = simulate("2026-05-30")
    b, _ = simulate("2026-05-31")
    monday, _ = simulate("2026-06-01", [a, b])
    note = monday.forecasts[1].period_conclusion
    note.source_dates = [date(2026, 5, 31)]
    note.summary = "legacy single source"
    legacy = Analysis.model_validate_json(monday.model_dump_json())
    _, prompt = simulate("2026-06-02", [b, legacy])
    assert prompt["previous_week"] is None and note.summary not in str(prompt)
    replacement, fresh = simulate("2026-06-02", [a, b, legacy])
    assert len(fresh["previous_week"]["summarize"]) == 2
    assert note.summary not in str(fresh)
    _, reused = simulate("2026-06-03", [a, b, legacy, replacement])
    assert reused["previous_week"]["summary"] == "weekly 2026-06-02"


def test_joint_rollover_reuses_closed_periods_and_keeps_verified_feedback(simulate, gemini):
    earliest, _ = simulate("2026-05-20")
    older, _ = simulate("2026-05-21", text="first-week-source")
    first, _ = simulate("2026-05-25", [earliest, older], text="qualified")
    superseded, _ = simulate("2026-05-28", text="superseded", hour=10)
    final, _ = simulate("2026-05-28", text="below", trends=(54, 86, 86))
    close, _ = simulate("2026-05-29", text="Friday", trends=(86, 94, 91))
    rows = [close, superseded, earliest, older, first, final]
    gemini.reset_mock()
    monday, prompt = simulate("2026-06-01", rows)
    gemini.research.assert_called_once()
    assert prompt["previous_conclusion"] is None
    assert prompt["previous_week"] == {
        "start": "2026-05-25",
        "end": "2026-05-31",
        "review_first": True,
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
        rows.append(again)
    later, prompt = simulate("2026-06-08", rows)
    assert prompt["previous_week"]["start"] == "2026-06-01"
    assert later.forecasts[2].period_conclusion == month
    dormant, prompt = simulate("2026-09-01", rows)
    assert not any(f.period_conclusion for f in dormant.forecasts)
    assert not prompt["previous_conclusion"] and not prompt["previous_month"]


def test_period_uses_final_valid_score_not_best_or_first(simulate):
    early, _ = simulate("2026-05-26", trends=(86, 95, 95))
    late, _ = simulate("2026-05-29", trends=(84, 54, 69))
    _, prompt = simulate("2026-06-01", [late, early])
    assert prompt["previous_week"] is None and prompt["previous_month"] is None


def test_month_excludes_low_weeks_and_week_straddling_month_end(simulate):
    early, _ = simulate("2026-09-08")
    second, _ = simulate("2026-09-09")
    low_start, _ = simulate("2026-09-15", [early, second])
    low, _ = simulate("2026-09-18", trends=(86, 54, 99))
    later, _ = simulate("2026-09-21", [low_start, low])
    friday, _ = simulate("2026-09-25")
    week, _ = simulate("2026-09-28", [low, later, friday])
    last, _ = simulate("2026-09-30", trends=(86, 86, 97))
    rows = [early, second, low_start, low, later, friday, week, last]
    october, prompt = simulate("2026-10-01", rows)
    assert prompt["previous_month"]["summarize"] == {
        "2026-09-13": "weekly 2026-09-15",
        "2026-09-27": "weekly 2026-09-28",
    }
    assert october.forecasts[2].period_conclusion.score_analysis_id == last.id
    _, next_week = simulate("2026-10-05", [*rows, october])
    assert next_week["previous_week"]["start"] == "2026-09-28"
    assert next_week["previous_month"]["summary"] == "monthly 2026-10-01"


def test_exchange_time_split_and_currency_guards(simulate, market):
    us = [simulate(day, ticker="AAPL")[0] for day in ("2026-05-30", "2026-05-31")]
    history = market.history.return_value
    monday = datetime(2026, 6, 1, 4, tzinfo=UTC)
    assert not calendar_periods(us, monday - timedelta(minutes=1), history)
    assert set(calendar_periods(us, monday, history)) == {30}
    history.currency = "USD"
    assert not calendar_periods(us, monday, history)
    history.currency = us[0].currency
    history.candles.append(bar(date(2026, 6, 1), split=2))
    assert not calendar_periods(us, monday, history)
    history.candles.clear()
    history.symbol = "MSFT"
    assert not calendar_periods(us, monday, history)


def test_calendar_sources_and_saved_dates_checked(simulate, market):
    sources = [simulate(day)[0] for day in ("2026-05-30", "2026-05-31")]
    record, _ = simulate("2026-06-01", sources)
    raw = record.model_dump()
    raw["forecasts"][1]["period_conclusion"]["end"] = date(2026, 6, 1)
    with pytest.raises(ValidationError):
        Analysis.model_validate(raw)
    record.forecasts[1].period_conclusion.confidence_index = 99
    assert not calendar_periods(
        [*sources, record], datetime(2026, 6, 2, tzinfo=TAIPEI), market.history.return_value
    )
    pending = calendar_periods(
        sources, datetime(2026, 6, 1, tzinfo=TAIPEI), market.history.return_value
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
