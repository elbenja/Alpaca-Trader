"""Defect 9: liquidity is judged on daily volume from the SIP feed, not on five 15-minute bars."""

import os

os.environ.setdefault("OPENAI_API_KEY", "test")

from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest

import buy_rules
import market_data
from config import MIN_VOLUME

TODAY = date(2026, 12, 10)
RISING = [100.0 + i for i in range(120)]


def bars(closes, volumes, last=TODAY):
    n = len(closes)
    return [{"t": (last - timedelta(days=n - 1 - i)).isoformat() + "T05:00:00Z", "c": c, "v": v}
            for i, (c, v) in enumerate(zip(closes, volumes))]


@pytest.fixture
def market(monkeypatch):
    """SPY is flat and liquid; AAPL rises, with the volumes a test gives it."""
    history = {"SPY": bars([100.0] * 120, [50e6] * 120)}
    monkeypatch.setattr(buy_rules, "get_daily_bars", lambda s: history[s])
    monkeypatch.setattr(buy_rules, "get_vix", lambda: (20.0, "2026-12-10"))
    monkeypatch.setattr(buy_rules, "next_earnings", lambda symbol, sessions: None)

    def blocked(volumes):
        history["AAPL"] = bars(RISING, volumes)
        return buy_rules.buy_blocked("AAPL")

    return blocked


# --- The rule, on daily bars ---

def test_minimum_is_one_million_shares_a_day():
    assert MIN_VOLUME == 1_000_000


@pytest.mark.parametrize("daily, blocked", [(999_999, True), (1_000_000, False)])
def test_average_daily_volume_below_the_minimum_blocks(market, daily, blocked):
    assert bool(market([daily] * 120)) is blocked


def test_the_average_covers_the_last_20_sessions(market):
    assert market([5e6] * 100 + [0.5e6] * 20)            # liquid once, thin now
    assert not market([0.5e6] * 100 + [5e6] * 20)        # thin once, liquid now


def test_the_reason_gives_the_number_and_its_source(market):
    assert market([500_000] * 120) == (
        "average daily volume 500,000 shares (20 sessions, SIP) is below 1,000,000")


def test_a_liquid_rising_name_passes(market):
    assert market([5e6] * 120) == ""


# --- The 15-minute screen no longer judges liquidity ---

def test_thin_15_minute_bars_do_not_drop_a_name_from_the_screen():
    rising = [{"c": 100 + i * 0.5, "v": 10} for i in range(30)]      # 10 shares a bar
    assert [c["symbol"] for c in market_data.get_momentum_candidates({"FICO": rising})] == ["FICO"]


def test_15_minute_bars_come_from_the_sip_feed(monkeypatch):
    seen = {}

    def get(url, headers=None, params=None, **kwargs):
        seen.update(params)
        r = MagicMock()
        r.json.return_value = {"bars": []}
        return r

    monkeypatch.setattr(market_data.requests, "get", get)
    market_data.get_bars(["AAPL"])
    assert seen["feed"] == "sip"
