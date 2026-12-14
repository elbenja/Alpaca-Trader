"""Tests for sell execution and DRY_RUN. Alpaca is faked; nothing reaches the network."""

import os

os.environ.setdefault("OPENAI_API_KEY", "test")  # main.py builds OpenAI clients on import

from unittest.mock import MagicMock

import pytest

import config
import trade_executor
from trade_executor import TradeExecutor


class FakeAlpaca:
    """Stands in for `requests`. Enforces the Alpaca rules that matter for exits."""

    def __init__(self, held=0, legs=()):
        self.held = held
        self.legs = list(legs)          # open order ids; each group holds all shares
        self.releases_shares = True     # False: cancels are accepted but never settle
        self.writes = []                # every POST/DELETE, in order

    @staticmethod
    def _resp(code, body=None):
        return MagicMock(status_code=code, text=str(body), json=lambda: body)

    def get(self, url, **kwargs):
        if "/v2/positions/" in url:
            if not self.held:
                return self._resp(404, {"message": "position does not exist"})
            free = 0 if self.legs else self.held
            return self._resp(200, {"qty": str(self.held), "qty_available": str(free),
                                    "side": "long"})
        if url.endswith("/v2/orders"):
            return self._resp(200, [{"id": i, "side": "sell"} for i in self.legs])
        raise AssertionError(f"unexpected GET {url}")

    def delete(self, url, **kwargs):
        self.writes.append(("DELETE", url.rsplit("/", 1)[1]))
        if self.releases_shares:
            self.legs = [i for i in self.legs if i != url.rsplit("/", 1)[1]]
        return self._resp(204)

    def post(self, url, json=None, **kwargs):
        self.writes.append(("POST", json))
        if json["side"] == "sell" and json.get("order_class") == "bracket":
            return self._resp(422, "take_profit.limit_price must be < stop_loss.stop_price")
        if json["side"] == "sell" and (self.legs or json["qty"] > self.held):
            return self._resp(403, "insufficient qty available for order")
        return self._resp(200, {"id": "order-1"})


@pytest.fixture
def broker(monkeypatch, tmp_path):
    fake = FakeAlpaca()
    monkeypatch.setattr(trade_executor, "requests", fake)
    monkeypatch.setattr(trade_executor, "TRADES_FILE", str(tmp_path / "trades.json"))
    monkeypatch.setattr(trade_executor, "time", MagicMock(), raising=False)  # no real sleeps
    monkeypatch.setattr(trade_executor, "get_atr", lambda symbol: None)      # no market data
    monkeypatch.setattr(trade_executor, "buy_blocked", lambda symbol: "")    # trend passes
    monkeypatch.setattr(trade_executor, "get_account", lambda: {"equity": "100000"})
    monkeypatch.setattr(trade_executor, "get_positions", lambda: [])
    monkeypatch.setattr(trade_executor, "DRY_RUN", False, raising=False)     # fake broker only
    return fake


def trade(side, qty, symbol="TSLA"):
    return TradeExecutor().execute_trade(symbol, qty, side, 400.0, 392.0, 420.0, "why")


# --- Defect 1: sells ---

def test_sell_cancels_open_legs_then_sends_plain_market_sell(broker):
    broker.held, broker.legs = 91, ["tp-leg", "sl-leg"]

    result = trade("sell", 91)

    assert result["status"] == "success"
    assert broker.writes == [
        ("DELETE", "tp-leg"),
        ("DELETE", "sl-leg"),
        ("POST", {"symbol": "TSLA", "qty": 91, "side": "sell",
                  "type": "market", "time_in_force": "day"}),
    ]


def test_sell_is_capped_at_shares_held(broker):
    """2026-06-22: the robot asked to sell 120 TSLA while holding 91."""
    broker.held = 91

    result = trade("sell", 120)

    assert result["qty"] == 91
    assert broker.writes[-1][1]["qty"] == 91


def test_partial_sell_keeps_requested_size(broker):
    broker.held = 91
    assert trade("sell", 30)["qty"] == 30


def test_sell_of_unheld_name_places_nothing(broker):
    """2026-09-08: the robot asked to sell 416 INTC after the position had closed."""
    result = trade("sell", 416, "INTC")

    assert result["status"] == "error"
    assert "no shares held" in result["reason"]
    assert broker.writes == []


def test_sell_is_not_sent_while_legs_still_hold_the_shares(broker):
    broker.held, broker.legs, broker.releases_shares = 91, ["sl-leg"], False

    result = trade("sell", 91)

    assert result["status"] == "error"
    assert all(method == "DELETE" for method, _ in broker.writes)


# --- DRY_RUN ---

def test_dry_run_is_a_real_bool_in_config():
    # Off since 14 Dec 2026. A string such as "False" would be truthy and
    # silently keep the robot in a dry run, so it must be a bool.
    assert isinstance(config.DRY_RUN, bool)


@pytest.mark.parametrize("act", [
    lambda: trade("buy", 10),
    lambda: trade("sell", 91),
    lambda: TradeExecutor().close_position("TSLA"),
], ids=["buy", "sell", "close"])
def test_dry_run_changes_nothing(broker, monkeypatch, act):
    monkeypatch.setattr(trade_executor, "DRY_RUN", True, raising=False)
    broker.held, broker.legs = 91, ["sl-leg"]

    assert act()["status"] == "dry_run"
    assert broker.writes == []
    assert not os.path.exists(trade_executor.TRADES_FILE)


# --- main.py: what happens after the executor returns ---

@pytest.mark.parametrize("decision, status, records_entry", [
    ("BUY", "success", True),
    ("SELL", "success", False),   # an exit is not a new open entry
    ("BUY", "dry_run", False),
])
def test_only_real_buys_open_a_performance_entry(
    monkeypatch, tmp_path, decision, status, records_entry
):
    monkeypatch.chdir(tmp_path)   # importing main opens trading_bot.log in the cwd
    import main

    entry = MagicMock()
    monkeypatch.setattr(main, "append_performance_entry", entry)
    monkeypatch.setattr(main, "notify_buy", MagicMock(), raising=False)  # no real push
    bot = MagicMock(tz=None)
    bot.executor.execute_trade.return_value = {"status": status, "order_id": "o1", "qty": 5}

    main.WealthAdvisorBot._execute_decision(
        bot, {"symbol": "TSLA", "decision": decision, "shares": 5}, {"price": 400.0},
        [{"advisor": "A", "recommendation": "BUY", "confidence": 80}],
    )

    assert entry.called is records_entry
