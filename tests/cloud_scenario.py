"""Manually run in an isolated job using a fresh, disposable spreadsheet only."""

import os
from datetime import datetime, timedelta
from unittest.mock import Mock

from tres_viae import server
from tres_viae.calibration import TAIPEI
from tres_viae.models import Candle, History, Quote, Research, Scenario
from tres_viae.research import analyze
from tres_viae.sheets import HEADERS, Sheets

symbol = "9999.TW"
today = datetime(2026, 12, 24, 15, 30, tzinfo=TAIPEI)
market = Mock()
market.profile.return_value = {"longName": "模擬研究企業", "sector": "軟體"}
income = {
    f"{y}-12-31": {
        "Total Revenue": 200,
        "Gross Profit": 80,
        "Operating Income": 40,
        "Net Income": y - 2000,
    }
    for y in [2025, 2024, 2023]
}
market.financials.return_value = {
    "currency": "TWD",
    "income": income,
    "balance_sheet": {d: {"Stockholders Equity": 100, "Total Assets": 250} for d in income},
    "cash_flow": {d: {"Operating Cash Flow": 35} for d in income},
}


def setup_prices(time):
    bars = []
    for i in range(300, 0, -1):
        d = time.date() - timedelta(days=i)
        if d.weekday() < 5:
            bars.append(
                Candle(
                    date=d, open=100, high=105, low=90 if i == 35 else 95, close=100, volume=1000
                )
            )
    market.history.return_value = History(
        symbol=symbol, currency="TWD", timezone="Asia/Taipei", candles=bars
    )
    market.price.return_value = Quote(symbol=symbol, price=100, currency="TWD", quoted_at=time)


def run():
    if (
        not os.getenv("SIMULATION_SHEET_ID")
        or os.environ["SIMULATION_SHEET_ID"] != os.environ["SPREADSHEET_ID"]
    ):
        raise RuntimeError("Missing isolated destination")
    mock = Mock(model=server.gemini.model)
    mock.research.return_value = Research(
        daily_conclusion="模擬基準維持，仍需追蹤。",
        change_summary="模擬",
        next_check="觀察毛利率",
        business="模擬",
        risks="模擬",
        scenarios=[
            Scenario(
                days=h, bear=85, base=110, bull=120, fundamentals=65, trend=50, explanation="模擬"
            )
            for h in (7, 30, 90)
        ],
    )
    with Sheets() as store:
        meta = store._request(params={"fields": "sheets(properties(title))"})["sheets"]
        if len(meta) != 1 or meta[0]["properties"]["title"] in HEADERS:
            raise RuntimeError("Only an empty worksheet may be used")
        if not store._empty(meta[0]["properties"]["title"]):
            raise RuntimeError("Nonempty destination")
        store.prepare(initialize=True)
        for offset in (140, 133, 126, 119, 112, 105, 1):
            when = today - timedelta(days=offset)
            setup_prices(when)
            if offset == 1:
                # Only yesterday's 7-day conclusion clears the text threshold.
                mock.research.return_value.scenarios[0].fundamentals = 95
                mock.research.return_value.scenarios[0].trend = 90
            prior = analyze(market, mock, symbol, "中性", now=when)
            store.save(prior)
    setup_prices(today)
    server.market = market
    res = server.run_evaluation(symbol, now=today - timedelta(hours=2))
    assert res["evaluated"] == 18 and not res["skipped"]
    assert all(r.eligibility == "eligible" for r in res["results"])
    repeat = server.run_evaluation(now=today - timedelta(hours=1))
    assert repeat["evaluated"] == 0 and len(repeat["calibration"]) == 6
    assert sum(r["eligible"] for r in repeat["calibration"]) == 18
    print("18 eligible results, 6 reviews, no duplicates", flush=True)
    real = server.gemini.research
    captured = []

    def verify(snapshot):
        captured.append(snapshot)
        assert snapshot["previous_conclusion"]["next_check"] == "觀察毛利率"
        assert [x["days"] for x in snapshot["verified_feedback"]] == [7, 30, 90]
        for x in snapshot["verified_feedback"]:
            assert x["n"] == x["inside_range"] == 6 and x["median_bias_pct"] == 10
        assert snapshot["price_support"]["support_20"] == 95
        assert snapshot["profitability"]["ratios_pct"]["roe"] == 25
        return real(snapshot)

    server.gemini.research = verify
    new = server.daily_analysis(symbol, now=today)
    assert not new.reused and new.previous_analysis_id == prior.id
    assert all(
        f.calibration.eligible == len(f.calibration.feedback_ids) == 6 for f in new.forecasts
    )
    assert all(f.calibration.version == "equal-v1" for f in new.forecasts)
    assert (new.price, new.support_20, new.support_60) == (100, 95, 90)
    assert new.profitability.changes_pp["net_margin"] == 0.5
    repeat = server.daily_analysis(symbol, "樂觀", now=today + timedelta(minutes=5))
    assert repeat.reused and new.id == repeat.id and len(captured) == 1
    with Sheets() as store:
        records = store.history()
        assert len(records) == 8 and records[0].forecasts == new.forecasts
        assert len(store.completed()) == 18 and len(store._rows("ConfidenceHistory")) == 24
    print(
        "PASS Gemini calls=1, previous conclusion, 3x6 labels, feedback, profitability, "
        "price/support=100/95/90, cache hit, 8 analyses, 24 scores",
        flush=True,
    )


if __name__ == "__main__":
    run()
