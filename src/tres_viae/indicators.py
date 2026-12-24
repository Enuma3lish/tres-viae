"""Deterministic price references and fiscal-period matched financial ratios."""

from datetime import date

from .models import History, Profitability

RATIOS = {
    "gross_margin": "毛利率",
    "operating_margin": "營業利益率",
    "net_margin": "淨利率",
    "roe": "ROE",
    "roa": "ROA",
}


def support(history: History, today: date) -> dict:
    # Skip the exchange's current day, which might still be trading.
    bars = sorted((c for c in history.candles if c.date < today), key=lambda c: c.date)
    for i in range(len(bars) - 1, -1, -1):
        if bars[i].split:
            bars = bars[i:]
            break

    def level(n):
        lows = [c.low for c in bars[-n:]]
        return min(lows) if len(lows) == n and None not in lows else None

    return {
        "support_20": level(20),
        "support_60": level(60),
        "support_as_of": bars[-1].date if bars else None,
    }


def profitability(statements: dict, today: date) -> Profitability:
    income = statements["income"]
    balances = statements["balance_sheet"]

    def annual(table):
        valid = []
        for key, row in table.items():
            try:
                period = date.fromisoformat(key)
            except ValueError:
                continue
            if period < today and row:
                valid.append(period)
        return sorted(valid, reverse=True)

    periods = annual(income)
    balance_dates = annual(balances)

    def prior(end, dates):
        return next((d for d in dates if 350 <= (end - d).days <= 380), None) if end else None

    def calculate(period):
        values = dict.fromkeys(RATIOS)
        if not period:
            return values
        row = income[period.isoformat()]
        revenue = row.get("Total Revenue")
        if revenue is not None and revenue > 0:
            for key, item in [
                ("gross_margin", "Gross Profit"),
                ("operating_margin", "Operating Income"),
                ("net_margin", "Net Income"),
            ]:
                if row.get(item) is not None:
                    values[key] = 100 * row[item] / revenue
        previous = prior(period, balance_dates)
        if previous and row.get("Net Income") is not None:
            for key, item in [("roe", "Stockholders Equity"), ("roa", "Total Assets")]:
                start = balances[previous.isoformat()].get(item)
                end = balances.get(period.isoformat(), {}).get(item)
                if start is not None and end is not None and min(start, end) > 0:
                    values[key] = 200 * row["Net Income"] / (start + end)
        return values

    current = periods[0] if periods else None
    previous = prior(current, periods)
    new, old = calculate(current), calculate(previous)
    changes = {
        k: round(new[k] - old[k], 2) if new[k] is not None and old[k] is not None else None
        for k in RATIOS
    }
    limits = []
    if not current:
        limits.append("缺年度損益表")
    elif any(new[k] is None for k in ("gross_margin", "operating_margin", "net_margin")):
        limits.append("營收非正值或損益項目不足")
    if new["roe"] is None or new["roa"] is None:
        limits.append("淨利或可比的期初期末正值權益、資產不足")
    if None in changes.values():
        limits.append("部分項目缺可比前期")
    return Profitability(
        period=current,
        previous_period=previous,
        ratios_pct={k: None if value is None else round(value, 2) for k, value in new.items()},
        changes_pp=changes,
        limitations=limits,
    )


def describe_profitability(data: Profitability) -> str:
    items = []
    for key, title in RATIOS.items():
        value, change = data.ratios_pct[key], data.changes_pp[key]
        shown = "—" if value is None else f"{value:.2f}%"
        if change is not None:
            shown += f"（年變化 {change:+.2f} 個百分點）"
        items.append(f"{title} {shown}")
    return "、".join(items) + ("。" + "。".join(data.limitations) if data.limitations else "")
