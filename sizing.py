"""
Position sizing — how many shares a buy may be, or why it is refused.
Sized on equity; buying power is margin and is never used.
"""

from config import (
    MAX_POSITIONS,
    MAX_SECTOR_PCT,
    MIN_CASH_PCT,
    STARTER_PCT,
)
from sectors import sector_of


def _value(position: dict) -> float:
    """Size of a position in dollars. A short uses up room like a long."""
    return abs(float(position["market_value"]))


def room_to_invest(equity: float, positions: list) -> float:
    """Dollars left before positions eat into the cash floor. Negative if over."""
    return equity * (1 - MIN_CASH_PCT) - sum(_value(p) for p in positions)


def starter_shares(symbol: str, price: float, equity: float, positions: list) -> tuple:
    """
    Return (shares, "") for a full starter position, or (0, reason) if it breaks
    a limit. A starter that doesn't fit is refused, not shrunk.
    """
    starter = equity * STARTER_PCT
    qty = int(starter / price)
    cost = qty * price
    sector = sector_of(symbol)
    in_sector = sum(_value(p) for p in positions if sector_of(p["symbol"]) == sector)
    room = room_to_invest(equity, positions)

    if any(p["symbol"] == symbol for p in positions):
        return 0, f"{symbol} is already held"
    if len(positions) >= MAX_POSITIONS:
        return 0, f"already at {MAX_POSITIONS} positions"
    if qty == 0:
        return 0, f"one share costs more than a starter (${starter:,.0f})"
    if cost > room:
        return 0, f"not enough cash: ${cost:,.0f} needed, ${room:,.0f} left to invest"
    if sector == "Unknown":
        return 0, f"sector of {symbol} is unknown"
    if in_sector + cost > equity * MAX_SECTOR_PCT:
        return 0, f"{sector} would be over {MAX_SECTOR_PCT:.0%} of equity"
    return qty, ""
