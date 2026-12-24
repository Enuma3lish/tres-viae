"""Independent, time-ordered calibration for each market, model and horizon."""

from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from itertools import permutations
from statistics import correlation, fmean, median, pstdev
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, Field

from .market import exchange_zone
from .models import (
    CONTEXT_VERSION,
    EQUAL,
    HORIZONS,
    Analysis,
    CalibrationStamp,
    Days,
    Forecast,
    Probability,
    Result,
    Weights,
)

# Percentage points, history window in calendar days, minimum distinct time blocks.
RULES = {7: (5, 365, 12), 30: (10, 730, 10), 90: (15, 1460, 8)}
TAIPEI = ZoneInfo("Asia/Taipei")
CUTS = (60, 75, 90)


def market_for(symbol: str) -> str:
    return "TW" if symbol.endswith((".TW", ".TWO")) else "US"


def zone(market: str) -> ZoneInfo:
    return TAIPEI if market == "TW" else ZoneInfo("America/New_York")


def group_for(market: str, model: str, days: int) -> str:
    return f"{market}/{model}/{CONTEXT_VERSION}/{days}"


@dataclass(frozen=True)
class Example:
    analysis_id: UUID
    symbol: str
    created: datetime
    verified: datetime
    forecast: Forecast
    bias: float
    inside: bool

    @property
    def block(self) -> int:
        return (self.created.date().toordinal() - 1) // self.forecast.days

    @property
    def hit(self) -> int:
        return int(round(abs(self.bias), 4) <= RULES[self.forecast.days][0])


class Curve(BaseModel):
    weights: Weights
    rates: tuple[Probability, Probability, Probability, Probability]

    def estimate(self, values: tuple[int, int, int]) -> float:
        return self.rates[bisect_right(CUTS, self.weights.score(values))]


class Trial(BaseModel):
    key: str
    started: AwareDatetime
    current: Curve
    candidate: Curve
    equal: Curve
    frequency: Probability

    def predict(self, values: tuple[int, int, int]) -> dict[str, float]:
        return {
            "current": self.current.estimate(values),
            "candidate": self.candidate.estimate(values),
            "equal": self.equal.estimate(values),
            "frequency": self.frequency,
        }


class State(BaseModel):
    market: str
    model: str
    days: Days
    checked: AwareDatetime
    decision: str = "collecting"
    eligible: int = 0
    blocks: int = 0
    weights: Weights = EQUAL
    version: str = "equal-v1"
    effective_at: AwareDatetime | None = None
    trial: Trial | None = None
    guard: Trial | None = None
    metrics: dict[str, float] = Field(default_factory=dict)

    @property
    def group(self) -> str:
        return group_for(self.market, self.model, self.days)

    @property
    def key(self) -> str:
        return f"{self.group}/{self.checked.astimezone(TAIPEI).date()}"

    def stamp(
        self,
        values: tuple[int, int, int],
        now: datetime,
        ids: list[UUID],
        eligible: int,
        prior: Forecast | None,
    ) -> CalibrationStamp:
        estimates = self.trial.predict(values) if self.trial else {}
        if self.guard:
            estimates.update(
                guard_new=self.guard.candidate.estimate(values),
                guard_old=self.guard.current.estimate(values),
            )
        return CalibrationStamp(
            version=self.version,
            weights=self.weights,
            as_of=now.astimezone(UTC),
            eligible=eligible,
            equal_score=EQUAL.score(values),
            feedback_ids=ids,
            experiment=self.trial.key if self.trial else None,
            estimates=estimates,
            evidence_change=round(prior.weights.score(values) - prior.confidence_index, 2)
            if prior
            else None,
            weight_change=round(self.weights.score(values) - prior.weights.score(values), 2)
            if prior
            else None,
        )


@dataclass
class Context:
    states: dict[int, State]
    feedback: list[dict]
    sources: dict[int, list[UUID]]
    counts: dict[int, int]
    history: list[Analysis] = field(default_factory=list)


def _unique(items: Iterable, key):
    """Identical retries count once. Conflicting copies are quarantined."""
    rows = {}
    for row in items:
        k = key(row)
        if k in rows and row != rows[k]:
            rows[k] = None
        else:
            rows[k] = row
    return {k: v for k, v in rows.items() if v is not None}


def collect(
    analyses: list[Analysis], scores: list[list], results: list[Result], model: str, now: datetime
) -> dict[str, list[Example]]:
    """Choose the final daily version before inspecting outcomes. Never infer missing labels."""
    daily = {}
    for a in _unique(analyses, lambda a: a.id).values():
        if a.created_at >= now:
            continue
        key = (a.symbol, a.created_at.astimezone(exchange_zone(a.symbol)).date())
        if key not in daily or (a.created_at, a.id) > (daily[key].created_at, daily[key].id):
            daily[key] = a
    components = _unique((row for row in scores if len(row) >= 7), lambda row: (row[0], row[2]))
    ready = _unique(
        (r for r in results if r.verified_at_utc and r.verified_at_utc < now),
        lambda r: (r.analysis_id, r.days),
    )
    by_close = {}
    for (symbol, origin), a in daily.items():
        market = market_for(symbol)
        if a.model != model or a.context_version != CONTEXT_VERSION or not a.has_context:
            continue
        if a.currency != ("TWD" if market == "TW" else "USD"):
            continue
        for f in a.forecasts:
            r = ready.get((a.id, f.days))
            row = components.get((str(a.id), f.days))
            if not r or not row or r.eligibility != "eligible" or not f.calibration:
                continue
            if row[1:7] != [symbol, f.days, *f.components, f.confidence_index]:
                continue
            if (
                len(row) < 11
                or row[10] != f.calibration.version
                or any(
                    not isinstance(value, int | float) or abs(value - expected) > 1e-9
                    for value, expected in zip(row[7:10], f.weights.vector, strict=True)
                )
            ):
                continue
            if (
                r.symbol != symbol
                or r.currency != a.currency
                or r.due_date != f.due_date
                or r.trading_date < f.due_date
                or r.trading_date >= r.verified_at_utc.astimezone(zone(market)).date()
                or r.verified_at_utc <= a.created_at
                or r.actual_close <= 0
                or origin < now.astimezone(zone(market)).date() - timedelta(days=RULES[f.days][1])
            ):
                continue
            bias = 100 * (f.base - r.actual_close) / r.actual_close
            if (
                round(abs(bias), 4) != r.base_error_pct
                or round(bias, 4) != r.bias_pct
                or (f.bear <= r.actual_close <= f.bull) != r.inside_range
            ):
                continue
            key = (symbol, f.days, r.trading_date)
            if key not in by_close or f.due_date < by_close[key].forecast.due_date:
                by_close[key] = Example(
                    a.id,
                    symbol,
                    a.created_at.astimezone(zone(market)),
                    r.verified_at_utc,
                    f,
                    bias,
                    r.inside_range,
                )
    groups = defaultdict(list)
    for item in by_close.values():
        groups[group_for(market_for(item.symbol), model, item.forecast.days)].append(item)
    return groups


class Ledger:
    def __init__(
        self,
        analyses: list[Analysis],
        scores: list[list],
        results: list[Result],
        states: list[State],
        model: str,
        now: datetime,
    ):
        self.now = now
        self.model = model
        self.analyses = analyses
        self.groups = collect(analyses, scores, results, model, now)
        self.states = {}
        for state in _unique(
            (s for s in states if s.checked <= now and s.model == model), lambda s: s.key
        ).values():
            if state.group not in self.states or self.states[state.group].checked < state.checked:
                self.states[state.group] = state

    def context(self, symbol: str) -> Context:
        states, feedback, sources, counts = {}, [], {}, {}
        market = market_for(symbol)
        for h in HORIZONS:
            group = group_for(market, self.model, h)
            states[h] = self.states.get(group) or State(
                market=market, days=h, model=self.model, checked=self.now
            )
            rows = self.groups.get(group, [])
            counts[h] = len(rows)
            recent = sorted(
                (e for e in rows if e.symbol == symbol),
                key=lambda e: (e.verified, e.created, e.analysis_id),
                reverse=True,
            )[:10]
            sources[h] = [e.analysis_id for e in recent]
            report = {"days": h, "n": len(recent)}
            if len(recent) >= 5:
                report.update(
                    median_error_pct=round(median(abs(e.bias) for e in recent), 4),
                    median_bias_pct=round(median(e.bias for e in recent), 4),
                    inside_range=sum(e.inside for e in recent),
                )
            else:
                report["status"] = "insufficient" if recent else "pending"
            feedback.append(report)
        # The Sheets batch already contains these analyses. Never fetch an extra table
        # or send raw ledger rows to the model for calendar summaries.
        # Two calendar months plus the leading partial week and DST margin.
        cutoff = self.now - timedelta(days=70)
        history = [
            a for a in self.analyses if a.symbol == symbol and cutoff <= a.created_at < self.now
        ]
        return Context(states, feedback, sources, counts, history)

    def reviews(self) -> list[State]:
        today = self.now.astimezone(TAIPEI).date()
        updates = []
        for market in ("TW", "US"):
            for h in HORIZONS:
                group = group_for(market, self.model, h)
                old = self.states.get(group)
                if old and (
                    not check_day(today, h) or old.checked.astimezone(TAIPEI).date() >= today
                ):
                    continue
                if old is None:
                    old = State(market=market, days=h, model=self.model, checked=self.now)
                updates.append(review(old, self.groups.get(group, []), self.now))
        return updates


def check_day(day: date, h: int) -> bool:
    if h == 7:
        return day.weekday() == 0
    return day.day == 1 and (h == 30 or day.month in (1, 4, 7, 10))


def weighted(rows: list[Example]):
    """One unit per block, divided equally by symbol, then by date."""
    counts = Counter((e.block, e.symbol) for e in rows)
    stocks = Counter(block for block, _ in counts)
    return [(e, 1 / (stocks[e.block] * counts[e.block, e.symbol])) for e in rows]


def fit(rows: list[Example], w: Weights) -> tuple[Curve, float]:
    data = weighted(rows)
    p0 = sum(e.hit * m for e, m in data) / len({e.block for e in rows})
    p0 = min(1.0, p0)
    bins = [[0.0, 0.0] for _ in range(4)]
    for e, m in data:
        i = bisect_right(CUTS, w.score(e.forecast.components))
        bins[i][0] += m * e.hit
        bins[i][1] += m
    # Pool adjacent inversions, applying the prior once per pooled bin.
    pools = []

    def rate(pool):
        return (pool[0] + 5 * p0) / (pool[1] + 5)

    for hits, n in bins:
        pools.append((hits, n, 1))
        while len(pools) > 1 and rate(pools[-2]) > rate(pools[-1]):
            right = pools.pop()
            left = pools.pop()
            pools.append(tuple(a + b for a, b in zip(left, right, strict=True)))
    return Curve(weights=w, rates=tuple(rate(p) for p in pools for _ in range(p[2]))), p0


def candidates(rows: list[Example], weights: Weights):
    cols = list(zip(*(e.forecast.components for e in rows), strict=True))
    for i, j in permutations(range(3), 2):
        if min(pstdev(cols[i]), pstdev(cols[j])) < 5 or abs(correlation(cols[i], cols[j])) > 0.95:
            continue
        vector = list(weights.vector)
        vector[i] -= 0.05
        vector[j] += 0.05
        if min(vector) >= 0.15 and max(vector) <= 0.55:
            yield Weights(fundamentals=vector[0], trend=vector[1], completeness=vector[2])


def choose(rows: list[Example], current: Weights) -> tuple[Weights, float] | None:
    """Compare the same rolling out-of-time folds for every candidate."""
    folds = []
    for block in sorted({e.block for e in rows})[-12:]:
        test = [e for e in rows if e.block == block]
        cutoff = min(e.created for e in test)
        train = [e for e in rows if e.verified < cutoff and e.block < block]
        if len(train) >= 10:
            folds.append((train, weighted(test)))
    if len(folds) < 3:
        return None

    def loss(w):
        losses = []
        for train, test in folds:
            curve, _ = fit(train, w)
            losses.append(
                sum(m * (curve.estimate(e.forecast.components) - e.hit) ** 2 for e, m in test)
            )
        return fmean(losses)

    best, minimum = current, loss(current)
    for option in candidates(rows, current):
        error = loss(option)
        if error < minimum - 1e-10:
            best, minimum = option, error
    return (best, minimum) if best != current else None


def metrics(rows: list[Example], label: str) -> tuple[float, float]:
    pairs = weighted(rows)
    mass = sum(m for _, m in pairs)
    residuals = defaultdict(float)
    brier = 0.0
    for e, m in pairs:
        estimate = e.forecast.calibration.estimates[label]
        brier += m * (estimate - e.hit) ** 2
        residuals[estimate] += m * (estimate - e.hit)
    return brier / mass, sum(abs(v) for v in residuals.values()) / mass


def matured(rows: list[Example], start: datetime, now: datetime, h: int, market: str):
    local = zone(market)
    first = start.astimezone(local).date()
    today = now.astimezone(local).date()
    blocks = defaultdict(list)
    for e in rows:
        # Only complete origin blocks. Leave a full forecast horizon for settlement.
        begin = date.fromordinal(e.block * h + 1)
        if begin >= first and e.created >= start and begin + timedelta(days=2 * h) <= today:
            blocks[e.block].append(e)
    return dict(sorted(blocks.items()))


def review(old: State, rows: list[Example], now: datetime) -> State:
    state = old.model_copy(deep=True)
    state.checked = now.astimezone(UTC)
    state.eligible = len(rows)
    state.blocks = len({e.block for e in rows})
    state.metrics = {}
    state.decision = "collecting"
    h = state.days
    if not check_day(now.astimezone(TAIPEI).date(), h):
        return state
    if old.guard and old.effective_at:
        tracked = [
            e
            for e in rows
            if e.forecast.calibration.version == old.version
            and {"guard_new", "guard_old"} <= e.forecast.calibration.estimates.keys()
        ]
        blocks = matured(tracked, old.effective_at, now, h, old.market)
        last = list(blocks)[-2:]
        if len(last) == 2 and last[1] - last[0] == 1 and all(len(blocks[b]) >= 10 for b in last):
            gaps = [
                metrics(blocks[b], "guard_new")[0] - metrics(blocks[b], "guard_old")[0]
                for b in last
            ]
            if min(gaps) >= 0.01:
                state.weights = old.guard.current.weights
                state.version = "rollback/" + state.key
                state.effective_at = state.checked
                state.guard = state.trial = None
                state.decision = "rollback"
                state.metrics = {"minimum_loss_increase": min(gaps)}
                return state

    n_hits = sum(e.hit for e in rows)
    sufficient = (
        len(rows) >= 60 and min(n_hits, len(rows) - n_hits) >= 10 and state.blocks >= RULES[h][2]
    )
    if old.trial:
        trial = old.trial
        cohort = [
            e
            for e in rows
            if e.forecast.calibration.experiment == trial.key
            and e.forecast.calibration.version == old.version
            and e.forecast.calibration.estimates.items()
            >= trial.predict(e.forecast.components).items()
        ]
        blocks = matured(cohort, trial.started, now, h, old.market)
        matched = [e for group in blocks.values() for e in group]
        state.decision = "observing"
        state.metrics = {"shadow_n": len(matched), "shadow_blocks": len(blocks)}
        if not sufficient or len(matched) < 30 or len(blocks) < 3:
            return state
        scores = {
            name: metrics(matched, name) for name in ("candidate", "current", "equal", "frequency")
        }
        wins = sum(
            metrics(b, "candidate")[0] < metrics(b, "current")[0]
            for b in list(blocks.values())[-3:]
        )
        state.metrics.update({f"brier_{k}": v[0] for k, v in scores.items()})
        state.metrics.update(
            wins=wins, ece_new=scores["candidate"][1], ece_old=scores["current"][1]
        )
        state.trial = None
        best = scores["candidate"][0]
        if (
            best <= scores["current"][0] - 0.005
            and best <= min(scores["equal"][0], scores["frequency"][0])
            and wins >= 2
            and scores["candidate"][1] <= scores["current"][1] + 1e-12
        ):
            state.decision = "promoted"
            state.guard = trial
            state.weights = trial.candidate.weights
            state.version = "adopt/" + state.key
            state.effective_at = state.checked
        else:
            state.decision = "rejected"
        return state

    if not sufficient:
        return state
    state.decision = "unchanged"
    selection = choose(rows, state.weights)
    if selection is None:
        return state
    choice, loss = selection
    candidate, p0 = fit(rows, choice)
    if max(candidate.rates) - min(candidate.rates) < 1e-9:
        return state
    state.trial = Trial(
        key=state.key,
        started=state.checked,
        current=fit(rows, state.weights)[0],
        candidate=candidate,
        equal=fit(rows, EQUAL)[0],
        frequency=p0,
    )
    state.decision = "observing"
    state.metrics = {"walk_forward_brier": loss}
    return state
