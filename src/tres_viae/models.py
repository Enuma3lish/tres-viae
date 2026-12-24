"""Data crossing the provider, MCP and persistence boundaries."""

from datetime import date, timedelta
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

Symbol = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_upper=True),
    Field(max_length=16),
]
Period = Literal["5d", "1mo", "3mo", "6mo", "1y", "2y"]
Personality = Literal["悲觀", "中性", "樂觀"]
Days = Literal[7, 30, 90]
HORIZONS = (7, 30, 90)
NEXT_DAY_MIN = 75
DAILY_CONCLUSION_MIN = 80
# Closing forecast horizon -> minimum score for the completed week or month.
PERIOD_MIN = {30: 80, 90: 85}
MIN_PERIOD_SOURCES = 2
PRIORITY_MIN = 90
Price = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Score = Annotated[int, Field(ge=0, le=100)]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
CONTEXT_VERSION = "daily-v2"
CONFIDENCE_LABEL = "\n信心指數（滿分 100，非命中率）"
Conclusion = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
PeriodText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Change = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
NextCheck = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class Quote(BaseModel):
    symbol: Symbol
    price: Price
    currency: Currency
    quoted_at: AwareDatetime
    may_be_delayed: bool = True


class Candle(BaseModel):
    date: date
    open: Price | None
    high: Price | None
    low: Price | None
    close: Price
    volume: int | None = Field(ge=0)
    dividend: float = 0
    split: float = 0


class History(BaseModel):
    symbol: Symbol
    currency: Currency
    timezone: str
    candles: list[Candle]


class Scenario(BaseModel):
    """Structured output supplied by the model for one horizon."""

    model_config = ConfigDict(extra="forbid")
    days: Days
    bear: Price
    base: Price
    bull: Price
    fundamentals: Score
    trend: Score
    explanation: str = Field(min_length=1, max_length=1200)

    @model_validator(mode="after")
    def check_order(self) -> Self:
        if not self.bear <= self.base <= self.bull:
            raise ValueError("Expected bear <= base <= bull")
        return self


class Research(BaseModel):
    weekly_conclusion: PeriodText | None = None
    monthly_conclusion: PeriodText | None = None
    daily_conclusion: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=280)
    ]
    change_summary: Change
    next_check: NextCheck
    business: str = Field(min_length=1, max_length=2000)
    risks: str = Field(min_length=1, max_length=1200)
    scenarios: list[Scenario] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def check_horizons(self) -> Self:
        if sorted(s.days for s in self.scenarios) != list(HORIZONS):
            raise ValueError("Need exactly one scenario for each of 7, 30 and 90 days")
        return self


Weight = Annotated[float, Field(ge=0.15, le=0.55)]
Probability = Annotated[float, Field(ge=0, le=1)]


class Weights(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    fundamentals: Weight = 1 / 3
    trend: Weight = 1 / 3
    completeness: Weight = 1 / 3

    @model_validator(mode="after")
    def total(self) -> Self:
        if abs(sum(self.vector) - 1) > 1e-9:
            raise ValueError("Weights must sum to one")
        return self

    @property
    def vector(self) -> tuple[float, float, float]:
        return self.fundamentals, self.trend, self.completeness

    def score(self, values: tuple[int, int, int]) -> float:
        return round(sum(w * x for w, x in zip(self.vector, values, strict=True)), 2)


EQUAL = Weights()


class CalibrationStamp(BaseModel):
    version: str
    weights: Weights
    as_of: AwareDatetime
    eligible: int = Field(ge=0)
    equal_score: float = Field(ge=0, le=100)
    experiment: str | None = None
    estimates: dict[str, Probability] = Field(default_factory=dict)
    feedback_ids: list[UUID] = Field(default_factory=list, max_length=10)
    evidence_change: float | None = None
    weight_change: float | None = None


class PeriodConclusion(BaseModel):
    """A completed calendar period. Dates, scores and provenance come from the backend."""

    start: date
    end: date
    score_analysis_id: UUID
    confidence_index: float = Field(ge=min(PERIOD_MIN.values()), le=100)
    # Existing single-source summaries remain readable in history.
    source_dates: list[date] = Field(min_length=1, max_length=7)
    summary: PeriodText

    @model_validator(mode="after")
    def check_sources(self) -> Self:
        if self.source_dates != sorted(set(self.source_dates)) or not all(
            self.start <= d <= self.end for d in self.source_dates
        ):
            raise ValueError("Invalid period sources")
        return self

    def matches(self, days: int, on: date) -> bool:
        if days not in PERIOD_MIN or self.confidence_index < PERIOD_MIN[days]:
            return False
        if days == 30:
            end = on - timedelta(days=on.weekday() + 1)
            return self.end == end and self.start == end - timedelta(days=6)
        end = on.replace(day=1) - timedelta(days=1)
        return (
            days == 90
            and self.end == end
            and self.start == end.replace(day=1)
            and all(d.weekday() == 6 for d in self.source_dates)
        )


class Forecast(Scenario):
    due_date: date
    focus_price: Price
    completeness: Score
    confidence_index: float = Field(ge=0, le=100)
    confidence_change: float | None = Field(default=None, ge=-100, le=100)
    calibration: CalibrationStamp | None = None
    period_conclusion: PeriodConclusion | None = None

    @property
    def components(self) -> tuple[int, int, int]:
        return self.fundamentals, self.trend, self.completeness

    @property
    def weights(self) -> Weights:
        return self.calibration.weights if self.calibration else EQUAL


class Profitability(BaseModel):
    period: date | None = None
    previous_period: date | None = None
    ratios_pct: dict[str, float | None]
    changes_pp: dict[str, float | None]
    limitations: list[str]


def confidence_line(forecasts: list[Forecast]) -> str:
    parts = []
    for f in sorted(forecasts, key=lambda f: f.days):
        change = "" if f.confidence_change is None else f"（{f.confidence_change:+.2f}）"
        parts.append(f"{f.days} 日 {f.confidence_index:.2f}{change}")
    return CONFIDENCE_LABEL + "　" + "、".join(parts)


class Analysis(BaseModel):
    id: UUID
    symbol: Symbol
    created_at: AwareDatetime
    quoted_at: AwareDatetime
    currency: Currency
    personality: Personality
    business: str
    risks: str
    forecasts: list[Forecast]
    # The first nine columns predate daily conclusions and remain valid for evaluation.
    daily_conclusion: Conclusion | None = None
    change_summary: Change | None = None
    next_check: NextCheck | None = None
    previous_analysis_id: UUID | None = None
    context_version: str | None = None
    model: str | None = None
    price: Price | None = None
    support_20: Price | None = None
    support_60: Price | None = None
    support_as_of: date | None = None
    profitability: Profitability | None = None
    profitability_summary: str | None = None

    @property
    def has_context(self) -> bool:
        return self.context_version in ("daily-v1", CONTEXT_VERSION) and all(
            (self.daily_conclusion, self.change_summary, self.next_check, self.model)
        )

    @model_validator(mode="after")
    def check_dates(self) -> Self:
        if sorted(f.days for f in self.forecasts) != list(HORIZONS):
            raise ValueError("Incomplete analysis")
        for forecast in self.forecasts:
            if forecast.period_conclusion and not forecast.period_conclusion.matches(
                forecast.days, self.created_at.date()
            ):
                raise ValueError("Conclusion does not match the preceding calendar period")
            if forecast.due_date != self.created_at.date() + timedelta(days=forecast.days):
                raise ValueError("Wrong forecast date")
            if self.has_context:
                stamp = forecast.calibration
                if self.context_version == CONTEXT_VERSION and not stamp:
                    raise ValueError("Missing scoring version")
                if stamp and (
                    stamp.as_of > self.created_at
                    or stamp.equal_score != EQUAL.score(forecast.components)
                ):
                    raise ValueError("Invalid scoring snapshot")
                expected = forecast.weights.score(forecast.components)
                if forecast.confidence_index != expected:
                    raise ValueError("Confidence index does not match its components")
                if (forecast.confidence_change is None) != (self.previous_analysis_id is None):
                    raise ValueError("Confidence comparison requires a prior analysis")
        if self.has_context and not self.daily_conclusion.endswith(confidence_line(self.forecasts)):
            raise ValueError("Daily confidence summary does not match forecasts")
        return self


class AnalysisView(Analysis):
    """The requested personality may differ from the one stored for evaluation."""

    reused: bool
    original_personality: Personality


class Result(BaseModel):
    analysis_id: UUID
    symbol: Symbol
    days: Days
    due_date: date
    trading_date: date
    currency: Currency
    actual_close: Price
    base_error_pct: float
    inside_range: bool
    personality: Personality
    focus_error_pct: float
    verified_at_utc: AwareDatetime | None = None
    eligibility: str | None = None
    bias_pct: float | None = None
