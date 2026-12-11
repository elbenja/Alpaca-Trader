"""
Holdings review — checks every position against the exit rules, every cycle.
Exits come only from here; the advisors look for buys.
"""

import logging
from datetime import date, datetime, timedelta

from config import (
    BROKEN_MAX_SESSIONS,
    MAX_NAME_PCT,
    NAME_CAP_SLACK,
    RULES_LIVE_DATE,
    TRIM_GAINS,
)
from market_data import get_account, get_clock, get_daily_bars, get_positions

logger = logging.getLogger(__name__)

RETURN_SESSIONS = 63                  # three months
MIN_BARS = RETURN_SESSIONS + 1


def _average(closes: list, n: int) -> float:
    return sum(closes[-n:]) / n


def _passes_trend(closes: list, spy: list) -> bool:
    """Close above the 50-day, 20-day above the 50-day, 3-month return beats SPY."""
    fifty = _average(closes, 50)
    return (
        closes[-1] > fifty
        and _average(closes, 20) > fifty
        and closes[-1] / closes[-MIN_BARS] > spy[-1] / spy[-MIN_BARS]
    )


def _day(bar: dict) -> date:
    return date.fromisoformat(bar["t"][:10])


def _sessions_broken(bars: list, spy_bars: list, live: date) -> int:
    """Closes in a row, up to the latest, that failed the trend since `live`."""
    closes, spy = [b["c"] for b in bars], [b["c"] for b in spy_bars]
    count = 0
    while min(len(closes), len(spy)) >= MIN_BARS:
        if _day(bars[len(closes) - 1]) < live or _passes_trend(closes, spy):
            break
        count += 1
        closes, spy = closes[:-1], spy[:-1]
    return count


def review_position(
    position: dict, equity: float, bars: list, spy_bars: list,
    trims: int, last_hour: bool, live: date,
):
    """
    Return (shares to sell, rule, why), or None to keep the position as it is.
    Raises ValueError if the price history can't support a decision.
    """
    symbol, qty = position["symbol"], int(float(position["qty"]))
    if qty <= 0:
        return None
    if min(len(bars), len(spy_bars)) < MIN_BARS or _day(bars[-1]) != _day(spy_bars[-1]):
        raise ValueError("not enough daily price history")

    closes, spy = [b["c"] for b in bars], [b["c"] for b in spy_bars]

    if not _passes_trend(closes, spy):
        sessions = _sessions_broken(bars, spy_bars, live)
        if last_hour and float(position["change_today"]) > 0:
            return qty, "broken_trend", "trend broken, sold into an up day"
        if sessions >= BROKEN_MAX_SESSIONS:
            return qty, "broken_trend", f"trend broken for {sessions} closes"
        logger.info(
            f"   {symbol}: trend broken, waiting for an up day "
            f"({sessions}/{BROKEN_MAX_SESSIONS} closes)"
        )
        return None

    two_below = (closes[-1] < _average(closes, 20)
                 and closes[-2] < _average(closes[:-1], 20))
    if trims >= len(TRIM_GAINS) and two_below:
        return qty, "runner", "two closes below the 20-day average after both trims"

    gain = float(position["unrealized_plpc"])
    trim = 0
    if trims < len(TRIM_GAINS) and gain >= TRIM_GAINS[trims]:
        trim = qty // (3 - trims)     # a third of the original: 1/3, then 1/2 of the rest

    excess = 0
    if float(position["market_value"]) > equity * (MAX_NAME_PCT + NAME_CAP_SLACK):
        excess = qty - int(equity * MAX_NAME_PCT / float(position["current_price"]))

    if trim:
        return max(trim, excess), "trim", f"up {gain:.1%}, trim {trims + 1} of {len(TRIM_GAINS)}"
    if excess:
        return excess, "name_cap", f"over {MAX_NAME_PCT:.0%} of equity"
    return None


def trims_taken(symbol: str, trades_log: list) -> int:
    """Trims sold since the symbol was last bought."""
    count = 0
    for trade in trades_log:
        if trade["symbol"] != symbol:
            continue
        if trade["side"] == "buy":
            count = 0
        elif trade.get("rule") == "trim":
            count += 1
    return count


def run_holdings_review(executor):
    """Review every holding and sell what the rules say."""
    logger.info("🔎 Reviewing holdings...")
    clock = get_clock()
    if not clock["is_open"]:
        logger.info("   Market is closed, skipping holdings review")
        return
    time_left = (datetime.fromisoformat(clock["next_close"])
                 - datetime.fromisoformat(clock["timestamp"]))

    equity = float(get_account()["equity"])
    spy_bars = get_daily_bars("SPY")
    for position in get_positions():
        symbol = position["symbol"]
        try:
            decision = review_position(
                position, equity, get_daily_bars(symbol), spy_bars,
                trims_taken(symbol, executor.trades_log),
                time_left <= timedelta(hours=1), RULES_LIVE_DATE,
            )
            if decision:
                qty, rule, why = decision
                logger.info(f"   {symbol}: sell {qty} ({rule}: {why})")
                executor.execute_trade(
                    symbol=symbol, qty=qty, side="sell",
                    entry_price=float(position["current_price"]),
                    stop_loss_price=0, take_profit_price=0,
                    reasoning=why, rule=rule,
                )
        except Exception as e:
            logger.error(f"   {symbol}: could not be reviewed: {e}")
