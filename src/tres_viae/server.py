"""All ten MCP tools. No external calls or credentials needed for discovery."""

from datetime import UTC, datetime
from threading import Lock
from typing import Annotated, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from .gemini import Gemini
from .market import YahooMarket, exchange_zone, symbol_for
from .models import Analysis, AnalysisView, History, Period, Personality, Quote, Symbol
from .research import analyze, evaluate, present
from .sheets import Sheets

market = YahooMarket()
gemini = Gemini()
write_lock = Lock()
analysis_lock = Lock()

mcp = FastMCP(
    "Tres Viae",
    mask_error_details=True,
    instructions="US and Taiwan equity research. Quotes may be delayed. Forecasts are estimates.",
)


@mcp.tool
def get_stock_price(symbol: Symbol) -> Quote:
    """Latest available regular-session quote with currency and exchange timestamp."""
    return market.price(symbol_for(symbol))


@mcp.tool
def get_stock_history(symbol: Symbol, period: Period = "1y") -> History:
    """Daily OHLCV, dividends and splits. Uses Yahoo auto_adjust=False."""
    return market.history(symbol_for(symbol), period)


@mcp.tool
def get_company_profile(symbol: Symbol) -> dict:
    """Company, sector, business summary and available ratios. Missing fields are null."""
    return market.profile(symbol_for(symbol))


@mcp.tool
def get_financials(symbol: Symbol, years: Annotated[int, Field(ge=1, le=4)] = 3) -> dict:
    """Annual income statements, balance sheets and cash flows in reporting currency."""
    return market.financials(symbol_for(symbol), years)


@mcp.tool
def get_stock_news(symbol: Symbol) -> dict:
    """Google Search news. Display unchanged with citations and Search suggestions. Do not store."""
    return gemini.search(symbol_for(symbol), "news")


@mcp.tool
def get_macro_analysis(symbol: Symbol) -> dict:
    """Google Search CPI/PPI/rates. Display unchanged with citations and suggestions. Do not store."""
    return gemini.search(symbol_for(symbol), "macro")


def daily_analysis(
    symbol: str,
    personality: Personality | None = None,
    force_refresh: bool = False,
    *,
    now: datetime | None = None,
) -> AnalysisView:
    """Keep the test clock internal. A new request never trusts a client-provided date."""
    symbol = symbol_for(symbol)
    # Cloud Run handles one request at a time. Serialize local clients as well.
    with analysis_lock, Sheets() as store:
        store.prepare(preload_daily=True)
        chosen = personality or store.default_personality()
        started = now or datetime.now(UTC)
        today, previous = store.daily_rows(symbol, started, force_refresh=force_refresh)
        if today and today.has_context and not force_refresh:
            print("Daily analysis: Sheets hit", flush=True)
            return present(today, chosen, reused=True)
        calibration = store.ledger(gemini.model, started).context(symbol)
        analysis = analyze(
            market, gemini, symbol, chosen, now=started, previous=previous, calibration=calibration
        )
        checked = now or datetime.now(UTC)
        if checked.astimezone(exchange_zone(symbol)).date() != analysis.created_at.date():
            raise ToolError("The exchange date changed during analysis. Retry for the new day.")
        if not force_refresh:
            latest, _ = store.daily_rows(symbol, checked, recheck=True)
            if latest and latest.has_context:
                return present(latest, chosen, reused=True)
        try:
            store.save(analysis)
        except ToolError:
            # An ambiguous batchUpdate timeout may have committed both tables.
            if analysis not in store.history(symbol):
                raise
        print(
            "Daily analysis: compared"
            if analysis.previous_analysis_id
            else "Daily analysis: baseline",
            flush=True,
        )
        return present(analysis, chosen, reused=False)


@mcp.tool
def analyze_stock(
    symbol: Symbol, personality: Personality | None = None, force_refresh: bool = False
) -> AnalysisView:
    """Reuse the exchange day's analysis, price, 20/60-session lows and profitability.

    A prior-day 7d score >= 75 carries risks and checks, >= 80 carries the conclusion.
    Weekly summaries need two eligible days and a closing 30d score >= 80.
    Monthly summaries need two eligible weeks and a closing 90d score >= 85.
    See period_conclusion on the 30 and 90 day forecasts. Scores >= 90 get reviewed first.
    force_refresh creates another paid forecast. Check quoted_at for freshness. Changing
    personality only changes displayed focus prices on reuse. 悲觀=bear, 中性=base, 樂觀=bull.
    """
    return daily_analysis(symbol, personality, force_refresh)


@mcp.tool
def manage_watchlist(
    action: Literal["list", "add", "remove"] = "list",
    symbol: Symbol | None = None,
) -> list[str]:
    """List shared tickers, or add/remove a single ticker. Returns the updated list."""
    if action != "list" and not symbol:
        raise ToolError("add and remove require a symbol.")
    ticker = symbol_for(symbol) if symbol else None
    with write_lock, Sheets() as store:
        store.prepare()
        return store.watchlist(action, ticker)


@mcp.tool
def get_analysis_history(
    symbol: Symbol | None = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 10,
) -> list[Analysis]:
    """Read the newest saved analyses first, optionally filtered by ticker."""
    ticker = symbol_for(symbol) if symbol else None
    with Sheets() as store:
        store.prepare()
        return store.history(ticker, limit)


def run_evaluation(symbol: str | None = None, *, now: datetime | None = None) -> dict:
    with write_lock, Sheets() as store:
        store.prepare()
        results, skipped = evaluate(market, store.history(symbol), store.completed(), now=now)
        if results:
            # A Cloud Run job may have finished during the Yahoo requests.
            completed = store.completed()
            results = [r for r in results if (r.analysis_id, r.days) not in completed]
            for result in results:
                result.verified_at_utc = (now or datetime.now(UTC)).astimezone(UTC)
            store.save_results(results)
        reviews = []
        if not symbol and store.calibration_ready:
            reviews = store.ledger(gemini.model, now or datetime.now(UTC)).reviews()
            store.save_reviews(reviews)
        return {
            "evaluated": len(results),
            "results": results,
            "skipped": skipped,
            "calibration": [
                {"group": s.group, "decision": s.decision, "eligible": s.eligible} for s in reviews
            ],
        }


@mcp.tool
def evaluate_predictions(symbol: Symbol | None = None) -> dict:
    """Evaluate and save due forecasts once per analysis and horizon. Never calls Gemini."""
    return run_evaluation(symbol_for(symbol) if symbol else None)
