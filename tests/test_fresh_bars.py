"""The 15-minute bars must be the latest ones, from regular hours, not today's first 50 from midnight."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest

import market_data

ET = ZoneInfo("America/New_York")


def et_bars(days, start="04:00", end="20:00"):
    """15-minute bars for each day in `days`, extended hours included, newest first."""
    bars = []
    for day in days:
        t = datetime.fromisoformat(f"{day}T{start}").replace(tzinfo=ET)
        stop = datetime.fromisoformat(f"{day}T{end}").replace(tzinfo=ET)
        while t < stop:
            bars.append({"t": t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "c": 100.0, "v": 1000})
            t += timedelta(minutes=15)
    return sorted(bars, key=lambda b: b["t"], reverse=True)


@pytest.fixture
def alpaca(monkeypatch):
    calls = []

    def get(url, headers=None, params=None, **kwargs):
        calls.append(params)
        r = MagicMock()
        r.json.return_value = {"bars": alpaca.payload, "symbol": "AAPL"}
        return r

    monkeypatch.setattr(market_data.requests, "get", get)
    alpaca.calls = calls
    alpaca.payload = []
    return alpaca


def times(bars):
    return [datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET) for b in bars]


def test_asks_for_the_newest_bars_of_the_last_week(alpaca):
    market_data.get_bars(["AAPL"])
    params = alpaca.calls[0]
    assert params["timeframe"] == "15Min"
    assert params["sort"] == "desc"
    assert params["limit"] >= 500          # a week of extended-hours bars fits in one page
    start = datetime.fromisoformat(params["start"].replace("Z", "+00:00"))
    assert timedelta(days=6) < datetime.now(timezone.utc) - start < timedelta(days=8)


def test_returns_the_latest_50_regular_hours_bars_oldest_first(alpaca):
    alpaca.payload = et_bars(["2026-12-09", "2026-12-10", "2026-12-11"], end="14:30")
    bars = market_data.get_bars(["AAPL"])["AAPL"]
    t = times(bars)
    assert len(bars) == 50
    assert t == sorted(t)
    assert t[-1] == datetime(2026, 12, 11, 14, 15, tzinfo=ET)      # the newest bar
    assert all((9, 30) <= (x.hour, x.minute) < (16, 0) for x in t)


@pytest.mark.parametrize("utc, kept", [
    ("2026-12-11T14:30:00Z", True),    # 09:30 EST
    ("2026-12-11T14:15:00Z", False),   # 09:15 EST, pre-market
    ("2026-12-11T20:45:00Z", True),    # 15:45 EST
    ("2026-12-11T21:00:00Z", False),   # 16:00 EST, after hours
    ("2026-07-10T13:30:00Z", True),    # 09:30 EDT
    ("2026-07-10T20:00:00Z", False),   # 16:00 EDT
], ids=["open EST", "pre EST", "last EST", "close EST", "open EDT", "close EDT"])
def test_regular_hours_follow_new_york_time(alpaca, utc, kept):
    alpaca.payload = [{"t": utc, "c": 100.0, "v": 1000}]
    assert bool(market_data.get_bars(["AAPL"])["AAPL"]) is kept


def test_fewer_bars_than_the_limit_are_all_kept(alpaca):
    alpaca.payload = et_bars(["2026-12-11"], start="09:30", end="11:00")
    assert len(market_data.get_bars(["AAPL"])["AAPL"]) == 6
