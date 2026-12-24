from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock

import pytest

from tres_viae.models import Candle, History, Quote, Research, Scenario
from tres_viae.research import analyze


@pytest.fixture(autouse=True)
def isolate_local_credentials(monkeypatch):
    monkeypatch.delenv("TRES_VIAE_GCLOUD_ACCOUNT", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


def bar(day, close=100, split=0):
    return Candle(date=day, open=100, high=120, low=80, close=close, volume=50, split=split)


@pytest.fixture
def market():
    market = Mock()
    market.price.return_value = Quote(
        symbol="2330.TW",
        price=100,
        currency="TWD",
        quoted_at=datetime(2026, 1, 2, 5, 30, tzinfo=UTC),
    )
    market.history.return_value = History(
        symbol="2330.TW",
        currency="TWD",
        timezone="Asia/Taipei",
        candles=[bar(date(2025, 10, 1) + timedelta(days=i), 90 + i) for i in range(60)],
    )
    market.profile.return_value = {"shortName": "Test", "sector": "Tech"}
    market.financials.return_value = {
        "currency": "TWD",
        "income": {"2025": {"Net Income": 30}},
        "balance_sheet": {"2025": {"Total Assets": 5}},
        "cash_flow": {"2025": {"Free Cash Flow": 7}},
    }
    return market


@pytest.fixture
def gemini():
    gemini = Mock()
    gemini.model = "test-model"
    gemini.research.return_value = Research(
        daily_conclusion="Rebound needs confirmation",
        change_summary="Baseline",
        next_check="Check the closing price versus the 20-day average",
        business="=untrusted input",
        risks="Uncertainty",
        scenarios=[
            Scenario(
                days=days,
                bear=80,
                base=100,
                bull=120,
                fundamentals=80,
                trend=60,
                explanation="Assumptions",
            )
            for days in [90, 7, 30]
        ],
    )
    return gemini


@pytest.fixture
def analysis(market, gemini):
    # Saturday in Taiwan. Friday in the US and on the quote.
    return analyze(market, gemini, "2330.TW", "樂觀", now=datetime(2026, 1, 2, 18, tzinfo=UTC))
