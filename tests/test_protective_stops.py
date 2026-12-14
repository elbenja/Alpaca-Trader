"""Defect 2: every long position always has a live GTC stop. Alpaca is faked."""

import os

os.environ.setdefault("OPENAI_API_KEY", "test")

import logging
from unittest.mock import MagicMock

import pytest

import market_data
import trade_executor
from trade_executor import TradeExecutor


def resp(code, body=None):
    return MagicMock(status_code=code, text=str(body), json=lambda: body)


class FakeAlpaca:
    def __init__(self):
        self.positions, self.orders, self.posts = [], [], []
        self.orders_status, self.reject = 200, set()

    def hold(self, symbol, qty, price, available=None):
        self.positions.append({
            "symbol": symbol, "qty": str(qty), "current_price": str(price),
            "qty_available": str(qty if available is None else available),
            "side": "long" if qty > 0 else "short",
        })

    def order(self, symbol, qty, type="stop", side="sell", filled=0):
        self.orders.append({"id": f"{symbol}-{type}", "symbol": symbol, "qty": str(qty),
                            "filled_qty": str(filled), "type": type, "side": side})

    def get(self, url, **kwargs):
        if url.endswith("/v2/positions"):
            return resp(200, self.positions)
        if url.endswith("/v2/orders"):
            return resp(self.orders_status, self.orders)
        raise AssertionError(f"unexpected GET {url}")

    def post(self, url, json=None, **kwargs):
        self.posts.append(json)
        if json["symbol"] in self.reject:
            return resp(422, "rejected")
        return resp(200, {"id": "new-order"})

    def delete(self, url, **kwargs):
        raise AssertionError("reconcile must never cancel an order")


@pytest.fixture
def broker(monkeypatch, tmp_path):
    fake = FakeAlpaca()
    monkeypatch.setattr(trade_executor, "requests", fake)
    monkeypatch.setattr(trade_executor, "get_positions", lambda: fake.positions, raising=False)
    monkeypatch.setattr(trade_executor, "get_account", lambda: {"equity": "100000"})
    monkeypatch.setattr(trade_executor, "get_atr", lambda symbol: 5.0, raising=False)
    monkeypatch.setattr(trade_executor, "buy_blocked", lambda symbol: "")    # trend passes
    monkeypatch.setattr(trade_executor, "TRADES_FILE", str(tmp_path / "trades.json"))
    monkeypatch.setattr(trade_executor, "DRY_RUN", False)  # fake broker only
    return fake


# --- The stop level: 2 x ATR below the price, clamped to 5-12% ---

@pytest.mark.parametrize("price, atr, expected", [
    (100.0, 4.0, 92.0),    # 8%: inside the band
    (100.0, 1.0, 95.0),    # 2%: widened to 5%
    (100.0, 9.0, 88.0),    # 18%: tightened to 12%
    (100.0, None, 88.0),   # no ATR: widest stop rather than no stop
])
def test_stop_level(price, atr, expected):
    assert trade_executor.stop_price(price, atr) == expected


# --- ATR ---

def bars(n, high=102.0, low=98.0, close=100.0):
    return [{"t": f"2026-01-{i + 1:02d}T05:00:00Z", "h": high, "l": low, "c": close}
            for i in range(n)]


@pytest.mark.parametrize("body, expected", [
    (bars(15), 4.0),
    (bars(14) + [{"t": "2026-01-15T05:00:00Z", "h": 112.0, "l": 110.0, "c": 111.0}],
     (13 * 4.0 + 12.0) / 14),        # a gap up counts from the previous close
    (bars(14), None),                # too little history
    (None, None),                    # Alpaca returns null when there are no bars
])
def test_atr_from_daily_bars(monkeypatch, body, expected):
    get = MagicMock(return_value=resp(200, {"bars": body}))
    monkeypatch.setattr(market_data.requests, "get", get)

    assert market_data.get_atr("TSLA") == (pytest.approx(expected) if expected else None)
    params = get.call_args.kwargs["params"]
    assert (params["timeframe"], params["feed"]) == ("1Day", "sip")


def test_atr_is_none_when_the_request_fails(monkeypatch):
    monkeypatch.setattr(market_data.requests, "get", MagicMock(side_effect=OSError("down")))
    assert market_data.get_atr("TSLA") is None


# --- Reconcile ---

def test_position_without_a_stop_gets_a_gtc_stop(broker):
    """TFC and 7 others on 2026-12-11: held with zero open orders."""
    broker.hold("TFC", 869, 50.0)

    TradeExecutor().reconcile_stops()

    assert broker.posts == [{"symbol": "TFC", "qty": 869, "side": "sell", "type": "stop",
                             "stop_price": 44.0, "time_in_force": "gtc"}]


def test_protected_position_is_left_alone(broker):
    broker.hold("TFC", 869, 50.0, available=0)
    broker.order("TFC", 869)
    TradeExecutor().reconcile_stops()
    assert broker.posts == []


def test_stop_is_not_duplicated_when_available_shares_look_free(broker):
    """A stop already on file wins over a stale qty_available."""
    broker.hold("TFC", 869, 50.0, available=869)
    broker.order("TFC", 869)
    TradeExecutor().reconcile_stops()
    assert broker.posts == []


def test_another_symbols_stop_is_not_protection(broker):
    broker.hold("TFC", 869, 50.0)
    broker.order("LEN", 869)
    TradeExecutor().reconcile_stops()
    assert [p["symbol"] for p in broker.posts] == ["TFC"]


def test_only_uncovered_shares_get_a_new_stop(broker):
    broker.hold("TFC", 869, 50.0, available=269)
    broker.order("TFC", 600)
    TradeExecutor().reconcile_stops()
    assert [p["qty"] for p in broker.posts] == [269]


@pytest.mark.parametrize("type, side", [("limit", "sell"), ("stop", "buy")])
def test_only_a_sell_stop_counts_as_protection(broker, type, side):
    broker.hold("TFC", 869, 50.0)
    broker.order("TFC", 869, type=type, side=side)
    TradeExecutor().reconcile_stops()
    assert len(broker.posts) == 1


def test_shares_reserved_by_a_pending_sell_are_not_double_sold(broker, caplog):
    broker.hold("TFC", 869, 50.0, available=0)
    broker.order("TFC", 869, type="market")
    TradeExecutor().reconcile_stops()
    assert broker.posts == []
    assert "TFC" in caplog.text and "NO STOP" in caplog.text


def test_short_position_is_reported_and_never_traded(broker, caplog):
    """PFE, -1716 shares on 2026-12-11."""
    broker.hold("PFE", -1716, 28.0)
    with caplog.at_level(logging.ERROR):
        TradeExecutor().reconcile_stops()
    assert broker.posts == []
    assert "PFE" in caplog.text and "SHORT" in caplog.text


def test_one_rejected_stop_does_not_block_the_others(broker, caplog):
    broker.hold("TSLA", 50, 350.0)
    broker.hold("TFC", 869, 50.0)
    broker.reject = {"TSLA"}
    with caplog.at_level(logging.ERROR):
        TradeExecutor().reconcile_stops()
    assert [p["symbol"] for p in broker.posts] == ["TSLA", "TFC"]
    assert "TSLA" in caplog.text and "NO STOP" in caplog.text


def test_nothing_is_placed_when_open_orders_cannot_be_read(broker, caplog):
    """Unknown is not the same as unprotected."""
    broker.hold("TFC", 869, 50.0)
    broker.orders_status = 500
    with caplog.at_level(logging.ERROR):
        TradeExecutor().reconcile_stops()
    assert broker.posts == []
    assert "reconcile" in caplog.text.lower()


def test_dry_run_places_no_stops(broker, monkeypatch, caplog):
    monkeypatch.setattr(trade_executor, "DRY_RUN", True)
    broker.hold("TFC", 869, 50.0)
    with caplog.at_level(logging.INFO):
        TradeExecutor().reconcile_stops()
    assert broker.posts == []
    assert "[DRY RUN]" in caplog.text and "TFC" in caplog.text


# --- New buys carry their own GTC stop ---

def test_buy_carries_a_gtc_stop_and_no_profit_target(broker):
    """The advisor's 2% stop and 5% target are ignored; the stop comes from the dial."""
    TradeExecutor().execute_trade("TSLA", 10, "buy", 100.0, 98.0, 105.0, "why")

    assert broker.posts == [{
        "symbol": "TSLA", "qty": 10, "side": "buy", "type": "market",
        "time_in_force": "gtc", "order_class": "oto", "stop_loss": {"stop_price": 90.0},
    }]


# --- It runs every cycle, whatever else happens ---

@pytest.mark.parametrize("case", ["no candidates", "cycle crashes"])
def test_every_cycle_reconciles(monkeypatch, tmp_path, case):
    monkeypatch.chdir(tmp_path)   # importing main opens trading_bot.log in the cwd
    import main

    account = MagicMock(side_effect=RuntimeError("boom") if case == "cycle crashes" else None)
    monkeypatch.setattr(main, "get_account", account)
    monkeypatch.setattr(main, "run_holdings_review", MagicMock())   # no network
    monkeypatch.setattr(main, "get_positions", MagicMock(return_value=[]))
    monkeypatch.setattr(main, "get_bars", MagicMock(return_value={}))
    monkeypatch.setattr(main, "get_clock", MagicMock(return_value={"is_open": True}))
    bot = MagicMock(tz=None)

    main.WealthAdvisorBot.run_analysis_cycle(bot)

    bot.executor.reconcile_stops.assert_called_once()
