"""Build bounded, exchange-local context from completed periods only."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from fastmcp.exceptions import ToolError

from .market import exchange_zone
from .models import (
    DAILY_CONCLUSION_MIN,
    MIN_PERIOD_SOURCES,
    PERIOD_MIN,
    PRIORITY_MIN,
    Analysis,
    History,
    PeriodConclusion,
    confidence_line,
)


def score_at(record: Analysis, days: int) -> float:
    return next(f.confidence_index for f in record.forecasts if f.days == days)


def daily_text(record: Analysis) -> str:
    return record.daily_conclusion.removesuffix(confidence_line(record.forecasts))


@dataclass
class Period:
    start: date
    end: date
    days: int
    last: Analysis
    sources: dict[date, str | dict]
    saved: PeriodConclusion | None = None

    def prompt(self) -> dict:
        """Do not expose scores, targets, ids or historical prompts to the model."""
        dates: dict[str, str | bool] = {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
        }
        if score_at(self.last, self.days) >= PRIORITY_MIN:
            dates["review_first"] = True
        if self.saved:
            return {**dates, "summary": self.saved.summary}
        return {**dates, "summarize": {d.isoformat(): s for d, s in self.sources.items()}}

    def finish(self, summary: str | None) -> PeriodConclusion:
        if self.saved:
            return self.saved
        if not summary:
            raise ToolError("Gemini omitted a required calendar conclusion.")
        return PeriodConclusion(
            start=self.start,
            end=self.end,
            score_analysis_id=self.last.id,
            confidence_index=score_at(self.last, self.days),
            source_dates=list(self.sources),
            summary=summary,
        )


def calendar_periods(
    records: list[Analysis], created: datetime, history: History
) -> dict[int, Period]:
    """A week belongs to the month of its Sunday, including at a joint rollover."""
    zone = exchange_zone(history.symbol)
    today = created.astimezone(zone).date()
    week_end = today - timedelta(days=today.weekday() + 1)
    month_end = today.replace(day=1) - timedelta(days=1)
    month_start = month_end.replace(day=1)
    last_split = max(
        (c.date for c in history.candles if c.split and c.date <= today), default=date.min
    )
    # Keep saved summaries from the first successful call, even after a forced refresh.
    # Select the final daily version *before* checking its score.
    daily: dict[date, Analysis] = {}
    saved: dict[tuple[int, date], PeriodConclusion] = {}
    for a in sorted(records, key=lambda x: (x.created_at, x.id)):
        if a.symbol != history.symbol or a.created_at >= created:
            continue
        day = a.created_at.astimezone(zone).date()
        if day < today:
            daily[day] = a
        if a.has_context and a.currency == history.currency:
            for f in a.forecasts:
                note = f.period_conclusion
                # Keep old single-source summaries readable without letting them
                # mask the first qualifying replacement after the policy change.
                if note and note.end < day and len(note.source_dates) >= MIN_PERIOD_SOURCES:
                    saved.setdefault((f.days, note.end), note)

    daily = {
        day: a
        for day, a in daily.items()
        if a.has_context
        and a.currency == history.currency
        and a.quoted_at.astimezone(zone).date() >= last_split
    }

    def period(start: date, end: date, days: int, sources: dict[date, str | dict]) -> Period | None:
        if len(sources) < MIN_PERIOD_SOURCES or start < last_split:
            return None
        last = next((daily[d] for d in reversed(daily) if start <= d <= end), None)
        if not last or score_at(last, days) < PERIOD_MIN[days]:
            return None
        note = saved.get((days, end))
        if note and (
            note.start != start
            or note.score_analysis_id != last.id
            or note.confidence_index != score_at(last, days)
            or not set(note.source_dates).issubset(sources)
        ):
            return None
        return Period(start, end, days, last, sources, note)

    def week(end: date) -> Period | None:
        start = end - timedelta(days=6)
        sources = {
            d: daily_text(a)
            for d, a in daily.items()
            if start <= d <= end and score_at(a, 7) >= DAILY_CONCLUSION_MIN
        }
        return period(start, end, 30, sources)

    result = {}
    latest = week(week_end)
    if latest:
        result[30] = latest

    # Only completed weeks with an existing summary can enter the month, except
    # the week closing in this very request. Do not backfill dormant weeks.
    weeks = {}
    sunday = month_start + timedelta(days=6 - month_start.weekday())
    while sunday <= month_end:
        closed = latest if sunday == week_end else week(sunday)
        if closed and closed.saved:
            weeks[sunday] = closed.saved.summary
        elif closed and sunday == week_end:
            weeks[sunday] = {"from_this_week": True}
        sunday += timedelta(days=7)
    monthly = period(month_start, month_end, 90, weeks)
    if monthly:
        result[90] = monthly
    return result
