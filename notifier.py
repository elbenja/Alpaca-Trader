"""
Notifier — Sends a phone push notification via ntfy.sh whenever the bot
buys an equity. A notification failure must never affect trade execution,
which has already completed by the time these functions are called.
"""

import logging
import requests
from config import NTFY_TOPIC, NTFY_URL

logger = logging.getLogger(__name__)


def notify_buy(symbol: str, qty: int, entry_price: float) -> None:
    """Push 'BUY {qty} {symbol} @ ${entry_price}' to the ntfy.sh topic."""
    if not NTFY_TOPIC:
        logger.warning("notify_buy: NTFY_TOPIC not configured, skipping notification")
        return
    try:
        message = f"BUY {qty} {symbol} @ ${entry_price:.2f}"
        resp = requests.post(
            f"{NTFY_URL}/{NTFY_TOPIC}", data=message.encode("utf-8"), timeout=5
        )
        resp.raise_for_status()
    except Exception as e:
        logger.warning(f"notify_buy: failed to send push for {symbol}: {e}")
