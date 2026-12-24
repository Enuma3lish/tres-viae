"""Deterministic calculations. Gemini supplies scenarios, never dates or final scores."""

from datetime import UTC, date, datetime, timedelta
from statistics import fmean
from uuid import UUID, uuid4

from fastmcp.exceptions import ToolError

from .calibration import Context, Ledger
from .continuity import calendar_periods, daily_text, score_at
from .gemini import Gemini
from .indicators import describe_profitability, profitability, support
from .market import YahooMarket, exchange_zone
from .models import (
    CONTEXT_VERSION,
    DAILY_CONCLUSION_MIN,
    NEXT_DAY_MIN,
    PRIORITY_MIN,
    Analysis,
    AnalysisView,
    Forecast,
    History,
    Personality,
    Result,
    confidence_line,
)


def present(analysis: Analysis, personality: Personality, *, reused: bool) -> AnalysisView:
    view = AnalysisView(
        **analysis.model_dump(), reused=reused, original_personality=analysis.personality
    )
    view.personality = personality
    for f in view.forecasts:
        f.focus_price = {"悲觀": f.bear, "中性": f.base, "樂觀": f.bull}[personality]
    return view


def prior_context(
    previous: Analysis | None, created: datetime, history: History
) -> tuple[dict | None, str]:
    if previous is None:
        return None, ""
    local = exchange_zone(history.symbol)
    day = previous.created_at.astimezone(local).date()
    if previous.symbol != history.symbol or not previous.has_context:
        return None, "前次結論缺漏或版本不相容"
    if not 1 <= (created.date() - day).days <= 30:
        return None, "前次日期異常或已超過 30 日"
    if previous.currency != history.currency:
        return None, "報價幣別已改變"
    quoted_day = previous.quoted_at.astimezone(local).date()
    if any(c.split and quoted_day < c.date <= created.date() for c in history.candles):
        return None, "期間發生拆股或併股"
    score = score_at(previous, 7)
    if created.date() - day != timedelta(days=1) or score < NEXT_DAY_MIN:
        return None, ""
    context: dict = {"date": day.isoformat(), "next_check": previous.next_check}
    if score < DAILY_CONCLUSION_MIN:
        context["risks"] = previous.risks[:1200]
    else:
        context["daily_conclusion"] = daily_text(previous)
        if score >= PRIORITY_MIN:
            context["review_first"] = True
    return context, ""


def summarize(history: History) -> dict:
    closes = [c.close for c in history.candles]
    return {
        "observations": len(closes),
        "sma20": fmean(closes[-20:]) if len(closes) >= 20 else None,
        "sma60": fmean(closes[-60:]) if len(closes) >= 60 else None,
        "return_20_sessions_pct": (closes[-1] / closes[-21] - 1) * 100
        if len(closes) > 20
        else None,
        "recent_daily": [c.model_dump(mode="json") for c in history.candles[-20:]],
    }


def analyze(
    market: YahooMarket,
    gemini: Gemini,
    symbol: str,
    personality: Personality,
    *,
    now: datetime | None = None,
    previous: Analysis | None = None,
    calibration: Context | None = None,
) -> Analysis:
    created = (now or datetime.now(UTC)).astimezone(exchange_zone(symbol))
    quote = market.price(symbol)
    history = market.history(symbol)
    if history.symbol != symbol or quote.symbol != symbol:
        raise ToolError("Unexpected market data symbol.")
    if history.currency != quote.currency:
        raise ToolError("Currency mismatch between quote and history.")
    context, reset_reason = prior_context(previous, created, history)
    profile = market.profile(symbol)
    statements = market.financials(symbol, years=3)
    levels = support(history, created.date())
    profits = profitability(statements, created.date())
    calibration = calibration or Ledger([], [], [], [], gemini.model, created).context(symbol)
    records = calibration.history
    if previous and not any(a.id == previous.id for a in records):
        records = [*records, previous]
    periods = calendar_periods(records, created, history)
    # Keep the prompt bounded even when a provider supplies a full annual report.
    if profile.get("longBusinessSummary"):
        profile["longBusinessSummary"] = profile["longBusinessSummary"][:4000]
    metrics = (
        "Total Revenue",
        "Gross Profit",
        "Net Income",
        "Diluted EPS",
        "Operating Income",
        "Total Assets",
        "Total Debt",
        "Stockholders Equity",
        "Operating Cash Flow",
        "Free Cash Flow",
    )
    compact = {
        name: {
            period: {k: v for k, v in row.items() if k in metrics and v is not None}
            for period, row in statements[name].items()
        }
        for name in ("income", "balance_sheet", "cash_flow")
    }
    checks = [
        bool(profile.get("longName") or profile.get("shortName")),
        bool(profile.get("sector")),
        len(history.candles) >= 60,
        *(any(periods.values()) for periods in compact.values()),
    ]
    completeness = round(100 * sum(checks) / len(checks))
    output = gemini.research(
        {
            "analysis_date": created.date().isoformat(),
            "previous_conclusion": context,
            "previous_week": periods[30].prompt() if 30 in periods else None,
            "previous_month": periods[90].prompt() if 90 in periods else None,
            "verified_feedback": calibration.feedback,
            "price_support": {
                k: v.isoformat() if isinstance(v, date) else v for k, v in levels.items()
            },
            "profitability": profits.model_dump(mode="json"),
            "quote": quote.model_dump(mode="json"),
            "profile": profile,
            "statement_currency": statements["currency"],
            "annual_financials": compact,
            "prices": summarize(history),
        }
    )
    # The numeric comparison remains independent of the text admission threshold.
    priors = {f.days: f for f in previous.forecasts} if previous and not reset_reason else {}
    summaries = {30: output.weekly_conclusion, 90: output.monthly_conclusion}
    forecasts = []
    for s in sorted(output.scenarios, key=lambda s: s.days):
        focus = {"悲觀": s.bear, "中性": s.base, "樂觀": s.bull}[personality]
        values = (s.fundamentals, s.trend, completeness)
        stamp = calibration.states[s.days].stamp(
            values,
            created,
            calibration.sources[s.days],
            calibration.counts[s.days],
            priors.get(s.days),
        )
        confidence = stamp.weights.score(values)
        forecasts.append(
            Forecast(
                **s.model_dump(),
                due_date=created.date() + timedelta(days=s.days),
                focus_price=focus,
                completeness=completeness,
                confidence_index=confidence,
                calibration=stamp,
                period_conclusion=periods[s.days].finish(summaries[s.days])
                if s.days in periods
                else None,
                confidence_change=round(confidence - priors[s.days].confidence_index, 2)
                if priors
                else None,
            )
        )
    return Analysis(
        id=uuid4(),
        symbol=symbol,
        created_at=created,
        quoted_at=quote.quoted_at,
        currency=quote.currency,
        personality=personality,
        business=output.business,
        risks=output.risks,
        forecasts=forecasts,
        daily_conclusion=output.daily_conclusion + confidence_line(forecasts),
        change_summary=(
            f"{reset_reason}，重新建立基準。" if reset_reason else output.change_summary
        ),
        next_check=output.next_check,
        previous_analysis_id=previous.id if priors else None,
        context_version=CONTEXT_VERSION,
        model=gemini.model,
        price=quote.price,
        **levels,
        profitability=profits,
        profitability_summary=describe_profitability(profits),
    )


def score(a: Analysis, f: Forecast, trading_date: date, close: float) -> Result:
    def error(target):
        return round(100 * abs(target - close) / close, 4)

    return Result(
        analysis_id=a.id,
        symbol=a.symbol,
        days=f.days,
        due_date=f.due_date,
        trading_date=trading_date,
        currency=a.currency,
        actual_close=close,
        base_error_pct=error(f.base),
        inside_range=f.bear <= close <= f.bull,
        personality=a.personality,
        focus_error_pct=error(f.focus_price),
        bias_pct=round(100 * (f.base - close) / close, 4),
        eligibility="eligible"
        if a.context_version == CONTEXT_VERSION and f.calibration
        else "legacy",
    )


def evaluate(
    market: YahooMarket,
    analyses: list[Analysis],
    completed: set[tuple[UUID, int]],
    *,
    now: datetime | None = None,
) -> tuple[list[Result], list[dict]]:
    """Check only prior exchange dates, since today's daily candle may still change."""
    now = now or datetime.now(UTC)
    pending: dict[str, list[tuple[Analysis, Forecast]]] = {}
    for a in analyses:
        today = now.astimezone(exchange_zone(a.symbol)).date()
        for f in a.forecasts:
            if f.due_date < today and (a.id, f.days) not in completed:
                pending.setdefault(a.symbol, []).append((a, f))

    results, skipped = [], []
    for symbol, pairs in pending.items():
        today = now.astimezone(exchange_zone(symbol)).date()
        try:
            history = market.history(
                symbol, start=min(a.created_at.date() for a, _ in pairs), end=today
            )
        except Exception:
            skipped.append({"symbol": symbol, "reason": "history_unavailable"})
            continue
        for a, f in pairs:
            info = {"analysis_id": str(a.id), "days": f.days, "symbol": symbol}
            candle = next((c for c in history.candles if f.due_date <= c.date < today), None)
            if not candle:
                skipped.append({**info, "reason": "awaiting_close"})
                continue
            # Yahoo can reflect later stock splits even with dividend adjustment off.
            if history.currency != a.currency or any(
                c.split for c in history.candles if c.date > a.created_at.date()
            ):
                skipped.append({**info, "reason": "check_currency_or_split"})
                continue
            result = score(a, f, candle.date, candle.close)
            result.verified_at_utc = now.astimezone(UTC)
            # A missing weekday may be a holiday or a data gap. Keep the published
            # result, but don't treat an ambiguous settlement as a calibration label.
            first_weekday = f.due_date
            while first_weekday.weekday() >= 5:
                first_weekday += timedelta(days=1)
            if candle.date != first_weekday:
                result.eligibility = "check_trading_date"
            results.append(result)
    return results, skipped
