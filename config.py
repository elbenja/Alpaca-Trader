"""
Wealth Advisor Bot — Configuration
All trading parameters, API config, and stock universe in one place.
"""

import os
from datetime import date, time
from dotenv import load_dotenv

# Load environment variables from .env.local
load_dotenv(".env.local")

# =============================================================================
# API Configuration
# =============================================================================

# Alpaca (Paper Trading)
ALPACA_API_KEY = os.getenv("ALPACA_API_KEY")
ALPACA_SECRET_KEY = os.getenv("ALPACA_SECRET_KEY")
ALPACA_BASE_URL = "https://paper-api.alpaca.markets"
ALPACA_DATA_URL = "https://data.alpaca.markets"


def require_paper(url: str) -> None:
    """Paper only: refuse to start against any other trading address."""
    if url != "https://paper-api.alpaca.markets":
        raise RuntimeError(f"Paper trading only: ALPACA_BASE_URL is {url!r}")


require_paper(ALPACA_BASE_URL)   # every module that trades imports this file
ALPACA_HEADERS = {
    "APCA-API-KEY-ID": ALPACA_API_KEY,
    "APCA-API-SECRET-KEY": ALPACA_SECRET_KEY,
}

# OpenAI
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
# GPT-4o is shut down in the API on 14 Jan 2027. Both models below reject
# max_tokens (use max_completion_tokens); gpt-6.2-sol takes only the default temperature.
OPENAI_MODEL = "gpt-6.2-sol"          # Advisors, Head Advisor and Form 4 analyst
OPENAI_REASONING_EFFORT = "low"      # gpt-6.2-sol refuses "none"
SUMMARY_MODEL = "gpt-6-luna"         # 2-3 sentence comment in the daily summary
OPENAI_TEMPERATURE = 0.3  # Daily comment only: Luna takes a temperature with reasoning off

# Notifications (ntfy.sh)
NTFY_URL = "https://ntfy.sh"
NTFY_TOPIC = os.getenv("NTFY_TOPIC")

# =============================================================================
# Trading Parameters
# =============================================================================

# When True, orders are logged but never sent to Alpaca . Set False Dec 14.
DRY_RUN = False

# Position sizing, as a share of equity (enforced in sizing.py)
STARTER_PCT = 0.075          # Size of a new position
MIN_CASH_PCT = 0.05          # Cash floor; positions never exceed the rest, so no margin
MAX_SECTOR_PCT = 0.40        # Maximum per sector
MAX_POSITIONS = 10           # Maximum simultaneous positions

# Protective stop: GTC, 2x the 14-day ATR below the price, clamped to 5-12%
ATR_PERIOD = 14
STOP_ATR_MULT = 2
STOP_MIN_PCT = 0.05
STOP_MAX_PCT = 0.12

# Entry rules (buy_rules.py)
EARNINGS_BLACKOUT = 3        # No new position this many sessions before earnings

# Exit rules (holdings_review.py)
RULES_LIVE_DATE = date(2026, 12, 14)  # Broken-trend closes are counted from here
# and the daily summary compares with SPY from here. Set it to the day DRY_RUN goes off.
BROKEN_MAX_SESSIONS = 5      # Sell a broken name after this many closes without a bounce
TRIM_GAINS = (0.10, 0.20)    # Sell a third at each gain
MAX_NAME_PCT = 0.15          # Cut a holding back to this share of equity...
NAME_CAP_SLACK = 0.01        # ...once it is this far over

# Volume filter
MIN_VOLUME = 1_000_000       # 20-session average daily volume, shares (SIP)

# Momentum thresholds (used for pre-filtering before sending to advisors)
RSI_PERIOD = 14
RSI_THRESHOLD = 55           # Pre-filter: RSI > 55 to send to advisors
MOMENTUM_LOOKBACK = 5        # Compare price to N bars ago
MOMENTUM_MIN_PCT = 0.005     # Minimum 0.5% price increase to consider

# =============================================================================
# Stock Universe (31 tickers)
# =============================================================================

STOCK_UNIVERSE = [
    # Tech Giants
    "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA",
    # Financials
    "BRK.B", "JPM", "V", "MA",
    # Healthcare / Consumer
    "JNJ", "WMT", "PG", "UNH", "DIS",
    # Semiconductors
    "AMD", "INTC", "QCOM", "AVGO",
    # Enterprise Tech
    "CSCO", "IBM",
    # User-added tickers
    "MU", "WDC", "FIX",
    # AI picks-and-shovels
    "SNDK", "ORCL", "CDNS", "FICO", "LITE", "STX",
]

# Sector mapping (for Portfolio Strategist diversification analysis)
SECTOR_MAP = {
    "AAPL": "Technology", "MSFT": "Technology", "GOOGL": "Technology",
    "AMZN": "Consumer Discretionary", "NVDA": "Semiconductors",
    "META": "Technology", "TSLA": "Consumer Discretionary",
    "BRK.B": "Financials", "JPM": "Financials", "V": "Financials",
    "MA": "Financials", "JNJ": "Healthcare", "WMT": "Consumer Staples",
    "PG": "Consumer Staples", "UNH": "Healthcare", "DIS": "Communication Services",
    "PYPL": "Financials", "ADBE": "Technology", "NFLX": "Communication Services",
    "CRM": "Technology", "AMD": "Semiconductors", "INTC": "Semiconductors",
    "QCOM": "Semiconductors", "AVGO": "Semiconductors",
    "CSCO": "Technology", "IBM": "Technology",
    "MU": "Semiconductors", "WDC": "Technology", "FIX": "Industrials",
    "SNDK": "Semiconductors", "ORCL": "Technology",
    "CDNS": "Technology", "FICO": "Technology",
    "LITE": "Technology", "STX": "Technology",
}

# =============================================================================
# Scheduling
# =============================================================================

MARKET_OPEN = time(9, 30)    # 9:30 AM ET
MARKET_CLOSE = time(16, 0)   # 4:00 PM ET
RUN_INTERVAL_MINUTES = 50    # Run every 50 minutes
TIMEZONE = "US/Eastern"

# =============================================================================
# Output / Logging
# =============================================================================

OUTPUT_DIR = os.path.dirname(os.path.abspath(__file__))
SUMMARIES_DIR = os.path.join(OUTPUT_DIR, "summaries")
TRADES_FILE = os.path.join(OUTPUT_DIR, "trades.json")
PERFORMANCE_LOG_FILE = os.path.join(OUTPUT_DIR, "performance_log.json")
PERFORMANCE_BRIEF_CACHE_FILE = os.path.join(OUTPUT_DIR, "performance_brief_cache.json")
