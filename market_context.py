"""
Market context — VIX, market and sector trend, earnings dates and headlines.
Every figure carries its source and date. Nothing is estimated: a source that
fails is reported as unavailable.
"""

import logging
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Optional

import pytz
import requests

from config import ALPACA_BASE_URL, ALPACA_DATA_URL, ALPACA_HEADERS, TIMEZONE
from market_data import get_daily_bars
from trend import average

logger = logging.getLogger(__name__)

VIX_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
EARNINGS_URL = "https://api.nasdaq.com/api/calendar/earnings"
WEB_HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "*/*"}
TIMEOUT = 30                 # seconds; Nasdaq can take 10 to answer

EARNINGS_LOOKAHEAD = 5       # sessions shown to the Sentiment Analyst
NEWS_DAYS = 7

SECTOR_ETFS = {
    "Technology": "XLK", "Semiconductors": "SMH", "Financials": "XLF",
    "Healthcare": "XLV", "Consumer Discretionary": "XLY",
    "Consumer Staples": "XLP", "Communication Services": "XLC",
    "Industrials": "XLI", "Energy": "XLE", "Materials": "XLB",
    "Utilities": "XLU", "Real Estate": "XLRE",
}


def _get(url: str, headers: dict, **params):
    resp = requests.get(url, headers=headers, params=params, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp


def _today():
    return datetime.now(pytz.timezone(TIMEZONE)).date()


def get_vix() -> tuple:
    """
    Cboe's latest official daily VIX close and its date. Raises if it can't be
    read, or is older than SPY's latest close.
    """
    day, _, _, _, close = _get(VIX_URL, WEB_HEADERS).text.split()[-1].split(",")
    day = datetime.strptime(day, "%m/%d/%Y").date().isoformat()
    latest = get_daily_bars("SPY")[-1]["t"][:10]
    if day < latest:
        raise ValueError(f"latest close is {day}, expected {latest}")
    return float(close), day


@lru_cache(maxsize=64)
def _reporting_on(day: str, today) -> set:
    """Symbols reporting earnings on a day. `today` keeps the cache to one day."""
    # Nasdaq sends 200 with "data": null on an error, and "rows": null on an empty day
    data = _get(EARNINGS_URL, WEB_HEADERS, date=day).json()["data"]
    return {row["symbol"] for row in data["rows"] or []}


def next_earnings(symbol: str, sessions: int) -> Optional[str]:
    """Date the company reports, if it is today or in the sessions after it. Raises if unknown."""
    today = _today()
    calendar = _get(
        f"{ALPACA_BASE_URL}/v2/calendar", ALPACA_HEADERS,
        start=today.isoformat(), end=(today + timedelta(days=sessions * 2 + 7)).isoformat(),
    ).json()
    if len(calendar) <= sessions:
        raise ValueError("market calendar is incomplete")
    for session in calendar[:sessions + 1]:
        if symbol in _reporting_on(session["date"], today):
            return session["date"]
    return None


def _vix_line() -> str:
    vix, day = get_vix()
    return f"VIX: {vix:.2f} (Cboe close, {day})"


def _trend_line(symbol: str) -> str:
    bars = get_daily_bars(symbol)
    closes = [b["c"] for b in bars]
    side = "above" if closes[-1] > average(closes, 50) else "below"
    return (f"{symbol}: {side} its 50-day average "
            f"(close ${closes[-1]:.2f}, {bars[-1]['t'][:10]}, Alpaca SIP)")


def _sector_line(sector: str) -> str:
    if sector not in SECTOR_ETFS:
        return "Sector ETF: no sector known for this stock"
    return f"Sector ETF for {sector}: {_trend_line(SECTOR_ETFS[sector])}"


def _earnings_line(symbol: str) -> str:
    day = next_earnings(symbol, EARNINGS_LOOKAHEAD)
    when = day or f"none in the next {EARNINGS_LOOKAHEAD} sessions"
    return f"Next earnings: {when} (Nasdaq calendar)"


def _headlines(symbol: str) -> str:
    start = (_today() - timedelta(days=NEWS_DAYS)).isoformat()
    news = _get(f"{ALPACA_DATA_URL}/v1beta1/news", ALPACA_HEADERS,
                symbols=symbol, start=start, limit=5, sort="desc").json()["news"]
    if not news:
        return f"No headlines in the last {NEWS_DAYS} days"
    return "Headlines (Alpaca news):\n" + "\n".join(
        f"- {n['created_at']} {n['source']}: {n['headline']}" for n in news
    )


def describe(symbol: str, sector: str) -> str:
    """The market context for one stock, as text for an advisor's prompt."""
    lines = []
    for build, args, missing in (
        (_vix_line, (), "VIX: unavailable"),
        (_trend_line, ("SPY",), "SPY: trend unavailable"),
        (_sector_line, (sector,), "Sector ETF: trend unavailable"),
        (_earnings_line, (symbol,), "Next earnings: unavailable"),
        (_headlines, (symbol,), "No headlines: the news feed is unavailable"),
    ):
        try:
            lines.append(build(*args))
        except Exception as e:
            logger.warning(f"Market context for {symbol}: {missing} ({e})")
            lines.append(missing)
    return "\n".join(lines)
