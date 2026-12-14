"""Defect 3: buys are sized from equity by fixed dials, enforced in code. Alpaca is faked."""

import os

os.environ.setdefault("OPENAI_API_KEY", "test")

from unittest.mock import MagicMock

import pytest

import trade_executor
from trade_executor import TradeExecutor


def pos(symbol, value):
    return {"symbol": symbol, "qty": "1" if value > 0 else "-1", "market_value": str(value)}


def size(symbol="AAPL", price=50.0, equity=100_000, positions=()):
    from sizing import starter_shares
    return starter_shares(symbol, price, equity, list(positions))


# --- The size: one starter is 7.5% of equity ---

def test_starter_is_seven_and_a_half_percent_of_equity():
    assert size(price=50.0) == (150, "")
    assert size(price=333.0) == (22, "")      # $7,326: rounds down, never over


def test_share_too_expensive_for_a_starter():
    qty, reason = size(price=8_000.0)
    assert qty == 0 and "starter" in reason


# --- The limits ---

def test_exposure_stops_at_95_percent_of_equity():
    """5% cash floor, which also means no margin."""
    diversified = [pos(s, 17_500) for s in ("JPM", "JNJ", "WMT", "DIS", "FIX")]   # 87.5%
    assert size(positions=diversified)[0] == 150
    diversified[0] = pos("JPM", 17_600)
    qty, reason = size(positions=diversified)
    assert qty == 0 and "cash" in reason


def test_a_short_uses_up_room_like_a_long():
    """PFE, 2026-12-11: short proceeds inflate cash but are not money to invest."""
    qty, reason = size(positions=[pos("PFE", -90_000)])
    assert qty == 0 and "cash" in reason


def test_sector_stops_at_40_percent():
    assert size("AMD", positions=[pos("NVDA", 32_500)])[0] == 150
    qty, reason = size("AMD", positions=[pos("NVDA", 32_600)])
    assert qty == 0 and "Semiconductors" in reason


def test_a_name_without_a_known_sector_is_not_bought():
    """Defect 10: "Unknown" was one shared bucket; now it is a refusal."""
    qty, reason = size("UBER", positions=[pos("AON", 1_000)])
    assert qty == 0 and "sector of UBER is unknown" in reason


def test_no_eleventh_position():
    symbols = ["JPM", "JNJ", "WMT", "DIS", "FIX", "AMZN", "NVDA", "AAPL", "V"]
    assert size("PG", positions=[pos(s, 1_000) for s in symbols])[0] == 150
    qty, reason = size("PG", positions=[pos(s, 1_000) for s in symbols + ["IBM"]])
    assert qty == 0 and "10" in reason


def test_a_held_name_is_not_added_to():
    qty, reason = size("AAPL", positions=[pos("AAPL", 7_500)])
    assert qty == 0 and "held" in reason


# --- The executor enforces it, whatever the advisor asks for ---

class FakeAlpaca:
    def __init__(self):
        self.equity, self.positions, self.open_orders, self.posts = 100_000, [], [], []
        self.price, self.orders_status = 100.0, 200

    def get(self, url, **kwargs):
        if url.endswith("/v2/orders"):
            return MagicMock(status_code=self.orders_status, json=lambda: self.open_orders)
        raise AssertionError(f"unexpected GET {url}")

    def post(self, url, json=None, **kwargs):
        """Orders fill at once."""
        self.posts.append(json)
        self.positions = self.positions + [pos(json["symbol"], json["qty"] * self.price)]
        return MagicMock(status_code=200, json=lambda: {"id": "o1"})


@pytest.fixture
def broker(monkeypatch, tmp_path):
    fake = FakeAlpaca()
    account = lambda: {"equity": str(fake.equity), "cash": "100000", "buying_power": "400000"}
    monkeypatch.setattr(trade_executor, "requests", fake)
    monkeypatch.setattr(trade_executor, "get_account", account, raising=False)
    monkeypatch.setattr(trade_executor, "get_positions", lambda: fake.positions)
    monkeypatch.setattr(trade_executor, "get_atr", lambda symbol: None)
    monkeypatch.setattr(trade_executor, "buy_blocked", lambda symbol: "")    # trend passes
    monkeypatch.setattr(trade_executor, "TRADES_FILE", str(tmp_path / "trades.json"))
    monkeypatch.setattr(trade_executor, "DRY_RUN", False)   # fake broker only
    return fake


def buy(symbol="AAPL", qty=400, price=100.0):
    return TradeExecutor().execute_trade(symbol, qty, "buy", price, 98.0, 105.0, "why")


def test_day_one_cannot_happen_again(broker):
    """2026-05-12: five buys of about $40K each on $100K of equity, on margin."""
    for symbol in ("TSLA", "INTC", "JPM", "NVDA", "JNJ"):
        buy(symbol, qty=400)

    assert [p["qty"] for p in broker.posts] == [75] * 5      # $7,500 each, $37,500 in all


def test_repeated_buys_never_pass_the_limits(broker):
    """Limits are checked against fresh positions, not a snapshot from the cycle's start."""
    for symbol in ("AAPL", "MSFT", "JPM", "V", "JNJ", "UNH", "WMT", "PG", "NVDA", "AMD",
                   "DIS", "FIX", "AMZN", "TSLA"):
        buy(symbol)

    assert len(broker.posts) == 10
    assert sum(float(p["market_value"]) for p in broker.positions) <= 95_000


def test_advisor_can_cut_the_size(broker):
    buy(qty=20)
    assert broker.posts[0]["qty"] == 20


def test_result_reports_the_size_really_bought(broker):
    assert buy(qty=400)["qty"] == 75


def test_refused_buy_sends_nothing_and_says_why(broker):
    broker.positions = [pos("AAPL", 7_500)]
    result = buy("AAPL")
    assert result["status"] == "error" and "held" in result["reason"]
    assert broker.posts == []


def test_no_buy_while_another_buy_is_unfilled(broker):
    """An unfilled buy is not in positions yet, so its size would be missed."""
    broker.open_orders = [{"id": "x", "symbol": "MSFT", "side": "buy"}]
    assert buy()["status"] == "error"
    assert broker.posts == []


def test_open_stops_do_not_block_a_buy(broker):
    broker.open_orders = [{"id": "x", "symbol": "MSFT", "side": "sell"}]
    assert buy()["status"] == "success"


def test_no_buy_when_the_account_cannot_be_read(broker, monkeypatch):
    monkeypatch.setattr(trade_executor, "get_account", MagicMock(side_effect=OSError("down")),
                        raising=False)
    assert buy()["status"] == "error"
    assert broker.posts == []


def test_no_buy_when_open_orders_cannot_be_read(broker):
    broker.orders_status = 500
    assert buy()["status"] == "error"
    assert broker.posts == []


# --- What the advisors are told ---

def context(positions=()):
    from market_data import build_portfolio_context
    return build_portfolio_context({"equity": "100000", "buying_power": "400000"},
                                   list(positions))


STOCK = {"symbol": "AAPL", "price": 50.0, "rsi": 60.0, "momentum": 1.0, "volume": 2e6}


def test_head_advisor_is_shown_the_dial_not_buying_power():
    from advisors.head_advisor import HeadAdvisor
    prompt = HeadAdvisor()._build_decision_prompt(STOCK, [], context())
    assert "150 shares" in prompt
    assert "400,000" not in prompt and "40%" not in prompt


def test_head_advisor_is_told_why_a_buy_is_blocked():
    from advisors.head_advisor import HeadAdvisor
    prompt = HeadAdvisor()._build_decision_prompt(STOCK, [], context([pos("JPM", 90_000)]))
    assert "0 shares" in prompt and "cash" in prompt


def test_advisors_are_not_shown_margin_buying_power():
    from advisors.risk_manager import RiskManager
    advisor = RiskManager()
    assert "400,000" not in advisor._build_user_message(STOCK, context())
    assert "buying power" not in advisor.system_prompt.lower()
