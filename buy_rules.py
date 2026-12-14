"""
Buy rules — what must be true before anything is bought, whatever the advisors say.
"""

import logging

from config import EARNINGS_BLACKOUT, MIN_VOLUME
from market_context import get_vix, next_earnings
from market_data import get_daily_bars
from trend import average, daily_facts, has_history, trend_failure

logger = logging.getLogger(__name__)


def buy_blocked(symbol: str) -> str:
    """Why the symbol may not be bought, or "" if every rule passes."""
    bars, spy_bars = get_daily_bars(symbol), get_daily_bars("SPY")
    if not has_history(bars, spy_bars):
        return "not enough daily price history"
    failure = trend_failure([b["c"] for b in bars], [b["c"] for b in spy_bars])
    if failure:
        return failure
    volume = average([b["v"] for b in bars], 20)
    if volume < MIN_VOLUME:
        return (f"average daily volume {volume:,.0f} shares (20 sessions, SIP) "
                f"is below {MIN_VOLUME:,}")

    try:
        vix, day = get_vix()
        logger.info(f"   VIX {vix:.2f} (Cboe close, {day})")
    except Exception as e:
        return f"VIX is unavailable: {e}"

    try:
        day = next_earnings(symbol, EARNINGS_BLACKOUT)
    except Exception as e:
        return f"earnings calendar is unavailable: {e}"
    if day:
        return f"reports earnings on {day}"
    return ""


def daily_trend(symbol: str):
    """The symbol's daily trend numbers for the advisors, or None if unavailable."""
    return daily_facts(get_daily_bars(symbol), get_daily_bars("SPY"))
