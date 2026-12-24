from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import bar

from tres_viae.calibration import (
    TAIPEI,
    Example,
    Ledger,
    State,
    check_day,
    review,
    weighted,
)
from tres_viae.indicators import profitability, support
from tres_viae.models import EQUAL, Forecast, Weights
from tres_viae.research import analyze, evaluate, score

AS_OF = datetime(2026, 12, 24, 7, tzinfo=UTC)
SIGNALS = [
    (30, 94),
    (90, 36),
    (70, 90),
    (20, 30),
    (35, 89),
    (85, 41),
    (90, 95),
    (33, 45),
    (38, 86),
    (86, 40),
]


def next_check(day, h):
    while not check_day(day.date(), h):
        day += timedelta(days=1)
    return day


def samples(state, start, nblocks, reverse=False):
    h = state.days
    examples = []
    for block in range(nblocks):
        day = start + timedelta(days=block * h)
        for i, (f, t) in enumerate(SIGNALS):
            values = (f, t, 100)
            stamp = state.stamp(values, day, [], 0, None)
            forecast = Forecast(
                days=h,
                bear=80,
                base=100,
                bull=120,
                focus_price=100,
                explanation="fixture",
                fundamentals=f,
                trend=t,
                completeness=100,
                due_date=day.date() + timedelta(days=h),
                confidence_index=state.weights.score(values),
                calibration=stamp,
            )
            good = (t >= 80) != reverse
            examples.append(
                Example(
                    uuid4(),
                    f"{2000 + i}.TW",
                    day,
                    day + timedelta(days=h + 1),
                    forecast,
                    1 if good else 25,
                    good,
                )
            )
    return examples


@pytest.mark.parametrize("days", [7, 30, 90])
def test_walk_forward_shadow_promote_reject_rollback(days):
    start = datetime(2020, 1, 1, 12, tzinfo=TAIPEI)
    initial = State(market="TW", model="test-model", days=days, checked=start)
    training = samples(initial, start, 12)
    first = next_check(start + timedelta(days=13 * days), days)
    assert review(initial, training[:59], first).decision == "collecting"
    trial = review(initial, training, first)
    assert trial.decision == "observing" and trial.weights == EQUAL
    assert trial.trial.candidate.weights.trend == pytest.approx(1 / 3 + 0.05)
    assert trial.trial.candidate.weights.completeness == EQUAL.completeness
    trial = State.model_validate_json(trial.model_dump_json())
    cohort_start = first + timedelta(days=days)
    shadow = samples(trial, cohort_start, 3)
    later = next_check(cohort_start + timedelta(days=days * 5), days)
    assert review(trial, training + shadow[:29], later).decision == "observing"
    assert (
        review(trial, training + samples(trial, cohort_start, 3, True), later).decision
        == "rejected"
    )
    # Perfect separation alone cannot pass when the frozen probabilities
    # underestimate the observed hit rate and worsen calibration error.
    perfect = review(trial, training + shadow, later)
    assert (
        perfect.decision == "rejected" and perfect.metrics["ece_new"] > perfect.metrics["ece_old"]
    )
    # In this independent cohort, observed group rates are 80% and 20%.
    shadow = [
        replace(e, bias=25 if e.hit else 1) if i % 10 < 2 else e for i, e in enumerate(shadow)
    ]
    promoted = review(trial, training + shadow, later)
    assert promoted.decision == "promoted" and promoted.weights != EQUAL
    assert promoted.metrics["wins"] == 3
    bad = samples(promoted, later + timedelta(days=days), 2, True)
    after = next_check(later + timedelta(days=days * 6), days)
    reverted = review(promoted, bad, after)
    assert reverted.decision == "rollback" and reverted.weights == EQUAL
    original = training[0]
    assert sum(w for _, w in weighted([original, original, training[1]])) == pytest.approx(1)
    assert original.forecast.calibration.weights == EQUAL


def records(analysis, n=12):
    analyses, scores, results = [], [], []
    for i in range(n):
        a = analysis.model_copy(deep=True)
        a.id = uuid4()
        a.created_at = AS_OF - timedelta(days=200 - i * 3)
        for f in a.forecasts:
            f.due_date = a.created_at.date() + timedelta(days=f.days)
            f.calibration.as_of = a.created_at
            scores.append(
                [
                    str(a.id),
                    a.symbol,
                    f.days,
                    *f.components,
                    f.confidence_index,
                    *f.weights.vector,
                    f.calibration.version,
                ]
            )
            r = score(a, f, f.due_date, 80)
            r.verified_at_utc = a.created_at + timedelta(days=f.days + 1)
            results.append(r)
        analyses.append(a)
    return analyses, scores, results


def test_collect_feedback_safeguards(analysis):
    a, s, r = records(analysis)

    def ctx():
        return Ledger(a, s, r, [], "test-model", AS_OF).context(analysis.symbol)

    assert ctx().counts == {7: 12, 30: 12, 90: 12}
    assert ctx().feedback[0] == {
        "n": 10,
        "days": 7,
        "median_bias_pct": 25,
        "median_error_pct": 25,
        "inside_range": 10,
    }
    assert not Ledger(a, s, r, [], "other-model", AS_OF).context(analysis.symbol).counts[7]
    r.append(r[0])
    assert ctx().counts[7] == 12
    r.append(r[0].model_copy(update={"actual_close": 81}))
    assert ctx().counts[7] == 11
    r[1].verified_at_utc = AS_OF
    r[4].eligibility = "check_trading_date"
    r[7].verified_at_utc = None
    r[10].currency = "USD"
    s[13][3] = 0
    assert ctx().counts[30] == 7
    s[16][7] = 0.22
    s[19][10] = "changed"
    assert ctx().counts[30] == 5
    old = a[-1].model_copy(
        update={"id": uuid4(), "created_at": a[-1].created_at + timedelta(seconds=1)}
    )
    a.append(old)
    assert ctx().counts[90] == 11
    a[0].model = "another"
    assert ctx().counts[90] == 10


def test_snapshot_feedback_and_weighted_confidence(analysis, market, gemini):
    a, s, r = records(analysis, 6)
    version = State(
        market="TW",
        model="test-model",
        days=7,
        checked=AS_OF - timedelta(hours=1),
        weights=Weights(fundamentals=1 / 3 - 0.05, trend=1 / 3 + 0.05),
        version="verified",
    )
    ctx = Ledger(a, s, r, [version], gemini.model, AS_OF).context(analysis.symbol)
    previous = analyze(market, gemini, analysis.symbol, "中性", now=AS_OF - timedelta(days=1))
    item = analyze(
        market, gemini, analysis.symbol, "中性", previous=previous, now=AS_OF, calibration=ctx
    )
    assert [f.confidence_index for f in item.forecasts] == [79, 80, 80]
    assert item.forecasts[0].calibration.weight_change == -1
    assert item.forecasts[0].calibration.evidence_change == 0
    assert len(item.forecasts[0].calibration.feedback_ids) == 6
    payload = gemini.research.call_args.args[0]
    assert payload["verified_feedback"][1]["n"] == 6
    assert "weights" not in str(payload) and "feedback_ids" not in str(payload)
    assert payload["profitability"]["ratios_pct"]["net_margin"] is None
    assert item.price == 100
    # Exercise the JSON path, including historical per-version validation.
    assert type(item).model_validate_json(item.model_dump_json()) == item


def test_calendar_and_empty_state():
    ledger = Ledger([], [], [], [], "test", AS_OF)
    first = ledger.reviews()
    assert len(first) == 6 and all(s.weights == EQUAL for s in first)
    assert not Ledger([], [], [], first, "test", AS_OF + timedelta(minutes=1)).reviews()
    assert check_day(date(2026, 12, 28), 7) and not check_day(date(2026, 12, 28), 30)
    assert check_day(date(2027, 2, 1), 30) and not check_day(date(2027, 2, 1), 90)
    assert check_day(date(2027, 4, 1), 90)


def test_financial_period_alignment_and_support(market):
    today = AS_OF.date()
    inc = {
        f"{year}-12-31": {
            "Total Revenue": 200,
            "Net Income": year - 2000,
            "Gross Profit": 80,
            "Operating Income": 40,
        }
        for year in (2023, 2024, 2025, 2026)
    }
    bal = {day: {"Stockholders Equity": 100, "Total Assets": 250} for day in inc}
    data = profitability({"income": inc, "balance_sheet": bal}, today)
    assert data.period == date(2025, 12, 31)
    assert data.ratios_pct == {
        "gross_margin": 40,
        "operating_margin": 20,
        "net_margin": 12.5,
        "roe": 25,
        "roa": 10,
    }
    assert data.changes_pp["net_margin"] == 0.5
    bal["2024-12-31"]["Stockholders Equity"] = -1
    inc["2025-12-31"]["Total Revenue"] = 0
    data = profitability({"income": inc, "balance_sheet": bal}, today)
    assert data.ratios_pct["roe"] is None and data.ratios_pct["net_margin"] is None
    hist = market.history.return_value
    hist.candles[0].low = 42
    hist.candles.append(bar(today))
    hist.candles[-1].low = 1
    assert support(hist, today)["support_20"] == 80
    assert support(hist, today)["support_60"] == 42
    hist.candles[-5].split = 2
    assert support(hist, today)["support_20"] is None


def test_nontrading_gap_recorded_but_not_used(analysis, market):
    f = analysis.forecasts[0]
    market.history.return_value.candles = [bar(f.due_date + timedelta(days=4))]
    results, _ = evaluate(market, [analysis], set(), now=AS_OF)
    assert results[0].eligibility == "check_trading_date" and results[0].verified_at_utc == AS_OF
