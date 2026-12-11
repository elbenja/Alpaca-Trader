"""
Trend filter — the momentum a stock needs to be bought, and to be kept.
Daily closes only: above the 50-day average, 20-day above the 50-day, and a
3-month return better than SPY.
"""

from market_data import get_daily_bars

RETURN_SESSIONS = 63                  # three months
MIN_BARS = RETURN_SESSIONS + 1


def average(closes: list, n: int) -> float:
    return sum(closes[-n:]) / n


def trend_failure(closes: list, spy: list) -> str:
    """Why the trend fails, or "" if it passes."""
    fifty = average(closes, 50)
    if closes[-1] <= fifty:
        return "price is below its 50-day average"
    if average(closes, 20) <= fifty:
        return "20-day average is below the 50-day"
    if closes[-1] / closes[-MIN_BARS] <= spy[-1] / spy[-MIN_BARS]:
        return "3-month return is behind SPY"
    return ""


def has_history(bars: list, spy_bars: list) -> bool:
    """Enough closes to judge the trend, ending on the same day as SPY's."""
    return (
        min(len(bars), len(spy_bars)) >= MIN_BARS
        and bars[-1]["t"][:10] == spy_bars[-1]["t"][:10]
    )


def buy_blocked(symbol: str) -> str:
    """Why the symbol may not be bought, or "" if its trend passes."""
    bars, spy_bars = get_daily_bars(symbol), get_daily_bars("SPY")
    if not has_history(bars, spy_bars):
        return "not enough daily price history"
    return trend_failure([b["c"] for b in bars], [b["c"] for b in spy_bars])
