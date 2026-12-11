"""
Daily Summary — end-of-day report that leads with numbers.

Code writes every number with its source and time: equity, today, since the
start and since the rules went live, each against SPY; each position with its
P&L and distance to its stop; today's trades with their rule. GPT-4o then adds
a 2-3 sentence comment written only from those numbers.
"""

import json
import logging
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

import requests
from openai import OpenAI

from config import (
    ALPACA_BASE_URL,
    ALPACA_DATA_URL,
    ALPACA_HEADERS,
    OPENAI_API_KEY,
    OPENAI_TEMPERATURE,
    RULES_LIVE_DATE,
    SUMMARIES_DIR,
    SUMMARY_MODEL,
    TRADES_FILE,
)
from market_data import get_account, get_positions

logger = logging.getLogger(__name__)

client = OpenAI(api_key=OPENAI_API_KEY)

NEW_YORK = ZoneInfo("America/New_York")
ROBOT_START = date(2026, 5, 12)   # $100,000, first day of trading

# Ensure summaries directory exists
os.makedirs(SUMMARIES_DIR, exist_ok=True)


# --- Inputs ---

def equity_history() -> dict:
    """{date: closing equity} from Alpaca's daily equity history, days with equity only."""
    resp = requests.get(
        f"{ALPACA_BASE_URL}/v2/account/portfolio/history",
        headers=ALPACA_HEADERS,
        params={"period": "5A", "timeframe": "1D"},
    )
    resp.raise_for_status()
    data = resp.json()
    return {
        datetime.fromtimestamp(t, NEW_YORK).date(): e
        for t, e in zip(data["timestamp"], data["equity"])
        if e
    }


def spy_closes() -> dict:
    """{date: close} for SPY, dividend-adjusted, from Alpaca SIP daily bars since before the start."""
    resp = requests.get(
        f"{ALPACA_DATA_URL}/v2/stocks/SPY/bars",
        headers=ALPACA_HEADERS,
        params={"timeframe": "1Day", "start": "2026-05-01", "feed": "sip",
                "adjustment": "all", "limit": 10000},
    )
    resp.raise_for_status()
    return {date.fromisoformat(b["t"][:10]): b["c"] for b in resp.json()["bars"] or []}


def open_stops() -> dict:
    """{symbol: stop price} from the account's open sell-stop orders."""
    resp = requests.get(
        f"{ALPACA_BASE_URL}/v2/orders",
        headers=ALPACA_HEADERS,
        params={"status": "open", "limit": 500},
    )
    resp.raise_for_status()
    return {
        o["symbol"]: float(o["stop_price"])
        for o in resp.json()
        if o["side"] == "sell" and o.get("stop_price")
    }


def todays_trades(today: date) -> list:
    """Records in trades.json dated today."""
    try:
        with open(TRADES_FILE) as f:
            trades = json.load(f)
    except FileNotFoundError:
        return []
    return [t for t in trades if datetime.fromisoformat(t["timestamp"]).date() == today]


def fetch(name: str, source):
    """(value, None) or (None, reason) when the source fails."""
    try:
        return source(), None
    except Exception as e:
        logger.warning(f"Daily summary: {name} unavailable: {e}")
        return None, str(e)


# --- Tables ---

def pct(x: float) -> str:
    return f"{x:+.2f}%"


def money(x: float) -> str:
    return f"{'+' if x >= 0 else '-'}${abs(x):,.2f}"


def against_spy(robot: float, spy, today: date, base_date: date) -> str:
    """SPY's return from base_date's close to today, and the robot's difference."""
    if spy and today in spy and base_date in spy:
        spy_ret = (spy[today] / spy[base_date] - 1) * 100
        return f"{pct(spy_ret)} | {robot - spy_ret:+.2f} pts"
    return "unavailable |"


def last_close_before(day: date, *series) -> date | None:
    days = [d for s in series if s for d in s if d < day]
    return max(days) if days else None


def overview(now, account, history, history_error, spy, spy_error) -> str:
    today = now.date()
    equity = float(account["equity"])
    stamp = now.strftime("%Y-%m-%d %H:%M ET")
    rows = [
        "| | Robot | SPY | Difference | Baseline / source |",
        "|---|---|---|---|---|",
        f"| Equity | ${equity:,.2f} | | | Alpaca account, {stamp} |",
    ]

    previous = last_close_before(today, history, spy)
    last_equity = float(account["last_equity"])
    robot = (equity / last_equity - 1) * 100
    rows.append(
        f"| Today | {money(equity - last_equity)} ({pct(robot)}) | "
        f"{against_spy(robot, spy, today, previous)} | from the {previous or 'previous'} close |"
    )

    for label, start in [
        (f"Since {ROBOT_START.day} {ROBOT_START:%b %Y}", ROBOT_START),
        (f"Since rules live, {RULES_LIVE_DATE.day} {RULES_LIVE_DATE:%b %Y}", RULES_LIVE_DATE),
    ]:
        base = last_close_before(start, history)
        if base is None:
            rows.append(f"| {label} | unavailable: {history_error or 'no equity history'} |")
            continue
        robot = (equity / history[base] - 1) * 100
        rows.append(
            f"| {label} | {pct(robot)} | {against_spy(robot, spy, today, base)} | from the {base} close |"
        )

    sources = (
        f"Sources: Alpaca account (equity, last close), Alpaca daily equity history, "
        f"SPY dividend-adjusted closes (Alpaca SIP daily bars), read {stamp}."
    )
    if spy_error:
        sources += f" SPY unavailable: {spy_error}."
    return "\n".join(rows) + "\n\n" + sources


def positions_table(positions, equity, stops, stops_error) -> str:
    rows = [
        "| Symbol | Shares | Value | % of equity | P&L | Today | Stop | To stop |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for p in positions:
        value, price = float(p["market_value"]), float(p["current_price"])
        if stops is None:
            stop = "unavailable |"
        elif p["symbol"] in stops:
            level = stops[p["symbol"]]
            stop = f"${level:,.2f} | {(level / price - 1) * 100:+.1f}%"
        else:
            stop = "none | NO STOP"
        rows.append(
            f"| {p['symbol']} | {float(p['qty']):g} | ${value:,.2f} | "
            f"{value / equity * 100:.1f}% | {float(p['unrealized_plpc']) * 100:+.1f}% | "
            f"{pct(float(p['change_today']) * 100)} | {stop} |"
        )
    if not positions:
        rows.append("| none | | | | | | | |")
    note = f"\n\nStops unavailable: {stops_error}." if stops_error else ""
    return "\n".join(rows) + note


def trades_table(trades) -> str:
    if not trades:
        return "No trades today."
    rows = ["| Time | Side | Shares | Symbol | Price | Rule |", "|---|---|---|---|---|---|"]
    for t in trades:
        rows.append(
            f"| {datetime.fromisoformat(t['timestamp']):%H:%M} | {t['side'].upper()} | "
            f"{t['qty']} | {t['symbol']} | ${float(t['entry_price']):,.2f} | "
            f"{t.get('rule') or 'not recorded'} |"
        )
    return "\n".join(rows)


# --- Comment ---

def comment(numbers: str) -> str:
    """2-3 sentences from GPT-4o on the numbers above, or why it is missing."""
    prompt = (
        "These are today's numbers for a paper-trading robot, written by code:\n\n"
        f"{numbers}\n\n"
        "Write a 2-3 sentences comment on them. Use only these numbers; add no new "
        "figures, forecasts or advice. Point out positions without a stop if any."
    )
    try:
        response = client.chat.completions.create(
            model=SUMMARY_MODEL,
            reasoning_effort="none",
            temperature=OPENAI_TEMPERATURE,
            messages=[
                {"role": "system", "content": "You comment briefly and factually on trading numbers."},
                {"role": "user", "content": prompt},
            ],
            max_completion_tokens=200,
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Daily summary comment failed: {e}")
        return f"Comment unavailable: {e}"


# --- Entry point ---

def run_daily_summary(now: datetime | None = None, summaries_dir: str = SUMMARIES_DIR) -> str | None:
    """Write summaries/YYYY-MM-DD.md, numbers first; return its path, or None if it cannot be saved."""
    now = now or datetime.now(NEW_YORK)
    stamp = now.strftime("%Y-%m-%d %H:%M ET")
    logger.info("Generating daily summary...")

    account = get_account()
    positions = get_positions()
    history, history_error = fetch("equity history", equity_history)
    spy, spy_error = fetch("SPY closes", spy_closes)
    stops, stops_error = fetch("open orders", open_stops)

    numbers = (
        f"{overview(now, account, history, history_error, spy, spy_error)}\n\n"
        f"## Positions (Alpaca positions; stops from Alpaca open orders, {stamp})\n\n"
        f"{positions_table(positions, float(account['equity']), stops, stops_error)}\n\n"
        f"## Today's trades (trades.json)\n\n"
        f"{trades_table(todays_trades(now.date()))}"
    )
    text = (
        f"# Daily Summary — {now:%Y-%m-%d}\n\n{numbers}\n\n"
        f"## Comment\n\n{comment(numbers)}\n"
    )

    filepath = os.path.join(summaries_dir, f"{now:%Y-%m-%d}.md")
    try:
        with open(filepath, "w") as f:
            f.write(text)
        logger.info(f"✅ Daily summary saved: {filepath}")
        return filepath
    except Exception as e:
        logger.error(f"Failed to save summary: {e}")
        return None
