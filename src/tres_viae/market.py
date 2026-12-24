"""Yahoo data stays transient. Use exchange dates for daily bars and actual quote timestamps."""

import math
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

import yfinance as yf
from fastmcp.exceptions import ToolError

from .models import Candle, History, Period, Quote


def symbol_for(value: str) -> str:
    symbol = value.strip().upper()
    if not re.fullmatch(r"(?:[A-Z]{1,6}(?:-[A-Z]{1,2})?|[0-9]{4,6}[A-Z]?\.TW[O]?)", symbol):
        raise ToolError("Use a US ticker (AAPL, BRK-B) or a Taiwan ticker (2330.TW, 6488.TWO).")
    return symbol


def exchange_zone(symbol: str) -> ZoneInfo:
    return ZoneInfo("Asia/Taipei" if symbol.endswith((".TW", ".TWO")) else "America/New_York")


def number(value) -> float | None:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


class YahooMarket:
    def _load(self, symbol: str, **window):
        ticker = yf.Ticker(symbol_for(symbol))
        frame = ticker.history(interval="1d", auto_adjust=False, actions=True, timeout=12, **window)
        metadata = ticker.history_metadata
        if not metadata.get("currency") or metadata.get("symbol", symbol) != symbol:
            raise ToolError(f"Missing or mismatched Yahoo data for {symbol}. Check the ticker.")
        return frame, metadata

    def price(self, symbol: str) -> Quote:
        _, meta = self._load(symbol, period="5d")
        timestamp = meta.get("regularMarketTime")
        price = number(meta.get("regularMarketPrice"))
        if isinstance(timestamp, (int, float)):
            timestamp = datetime.fromtimestamp(timestamp, exchange_zone(symbol))
        if not price or not isinstance(timestamp, datetime) or not timestamp.tzinfo:
            raise ToolError(f"Yahoo did not provide a timestamped price for {symbol}.")
        return Quote(symbol=symbol, currency=meta["currency"], quoted_at=timestamp, price=price)

    def history(
        self,
        symbol: str,
        period: Period = "1y",
        *,
        start: date | None = None,
        end: date | None = None,
    ) -> History:
        window = {"start": start, "end": end} if start else {"period": period}
        frame, meta = self._load(symbol, **window)
        bars = []
        for dt, row in frame.sort_index().iterrows():
            close = number(row.get("Close"))
            if not close or close < 0:
                continue
            bars.append(
                Candle(
                    date=dt.date(),
                    open=number(row.get("Open")),
                    high=number(row.get("High")),
                    low=number(row.get("Low")),
                    close=close,
                    volume=number(row.get("Volume")),
                    dividend=number(row.get("Dividends")) or 0,
                    split=number(row.get("Stock Splits")) or 0,
                )
            )
        if not bars and start is None:
            raise ToolError(f"No daily prices available for {symbol}.")
        return History(
            symbol=symbol,
            currency=meta["currency"],
            timezone=meta["exchangeTimezoneName"],
            candles=bars,
        )

    def profile(self, symbol: str) -> dict:
        info = yf.Ticker(symbol_for(symbol)).info
        if not info.get("shortName") and not info.get("longName"):
            raise ToolError(f"No company profile available for {symbol}.")
        text = (
            "shortName",
            "longName",
            "exchange",
            "industry",
            "sector",
            "country",
            "currency",
            "financialCurrency",
            "website",
            "longBusinessSummary",
        )
        metrics = (
            "marketCap",
            "trailingEps",
            "trailingPE",
            "priceToBook",
            "dividendYield",
            "targetMeanPrice",
            "targetHighPrice",
            "targetLowPrice",
        )
        return {
            "symbol": symbol,
            **{k: info.get(k) for k in text},
            **{k: number(info.get(k)) for k in metrics},
        }

    def financials(self, symbol: str, years: int = 3) -> dict:
        ticker = yf.Ticker(symbol_for(symbol))
        result = {"symbol": symbol, "currency": ticker.info.get("financialCurrency")}
        for key, frame in (
            ("income", ticker.financials),
            ("balance_sheet", ticker.balance_sheet),
            ("cash_flow", ticker.cashflow),
        ):
            result[key] = {
                dt.date().isoformat(): {str(k): number(v) for k, v in frame[dt].items()}
                for dt in frame.columns[:years]
            }
        return result
