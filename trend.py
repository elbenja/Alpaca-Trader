"""
Trend filter — the momentum a stock needs to be bought, and to be kept.
Daily closes only: above the 50-day average, 20-day above the 50-day, and a
3-month return better than SPY.
"""

from market_data import calculate_rsi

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


def daily_facts(bars: list, spy_bars: list):
    """The daily numbers the advisors judge the trend on, or None without enough history."""
    if not has_history(bars, spy_bars):
        return None
    closes = [b["c"] for b in bars]
    spy = [b["c"] for b in spy_bars]
    avg20 = average(closes, 20)
    return {
        "date": bars[-1]["t"][:10],
        "close": closes[-1],
        "avg20": avg20,
        "avg50": average(closes, 50),
        "above20_pct": (closes[-1] / avg20 - 1) * 100,
        "rsi": calculate_rsi(bars),
        "return5_pct": (closes[-1] / closes[-6] - 1) * 100,
        "return3m_pct": (closes[-1] / closes[-MIN_BARS] - 1) * 100,
        "spy3m_pct": (spy[-1] / spy[-MIN_BARS] - 1) * 100,
    }


def format_daily(facts) -> str:
    """The Daily Trend section of an advisor's prompt."""
    if not facts:
        return "Daily trend: unavailable"
    return (
        f"--- Daily Trend (Alpaca SIP daily bars, close of {facts['date']}) ---\n"
        f"Close: ${facts['close']:.2f} | 20-day average: ${facts['avg20']:.2f} | "
        f"50-day average: ${facts['avg50']:.2f}\n"
        f"Distance from 20-day average: {facts['above20_pct']:+.1f}%\n"
        f"RSI (14 days): {facts['rsi']:.1f}\n"
        f"5-session return: {facts['return5_pct']:+.1f}%\n"
        f"3-month return: {facts['return3m_pct']:+.1f}% vs SPY {facts['spy3m_pct']:+.1f}%"
    )
