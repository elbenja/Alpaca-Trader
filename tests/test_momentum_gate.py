"""Defect 5: nothing is bought unless its daily trend passes, whatever the advisors say."""

import os

os.environ.setdefault("OPENAI_API_KEY", "test")

from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest

import buy_rules
import trade_executor
from trade_executor import TradeExecutor

TODAY = date(2026, 12, 10)


def bars(closes, last=TODAY):
    n = len(closes)
    return [{"t": (last - timedelta(days=n - 1 - i)).isoformat() + "T05:00:00Z", "c": c,
             "v": 5e6}
            for i, c in enumerate(closes)]


RISING = [100.0 + i for i in range(120)]
FALLING = [220.0 - i for i in range(120)]
FLAT = [100.0] * 120

BELOW_50 = RISING[:-1] + [150.0]
CROSSED_AVERAGES = [200.0] * 70 + [180.0] * 30 + [100.0] * 19 + [300.0]   # 20-day under 50-day
SPY_DOUBLING = [10.0 * 1.02 ** i for i in range(120)]


@pytest.fixture
def market(monkeypatch):
    """Daily history by symbol. SPY is flat and everything else rises unless a test says so."""
    history = {"SPY": bars(FLAT)}
    monkeypatch.setattr(buy_rules, "get_daily_bars", lambda s: history.get(s, bars(RISING)))
    monkeypatch.setattr(buy_rules, "get_vix", lambda: (20.0, "2026-12-10"))    # not tested here
    monkeypatch.setattr(buy_rules, "next_earnings", lambda symbol, sessions: None)
    return history


# --- The rule ---

def test_strong_name_passes(market):
    assert buy_rules.buy_blocked("AAPL") == ""


@pytest.mark.parametrize("closes, spy, why", [
    (BELOW_50, [220.0 - i for i in range(120)], "below its 50-day"),
    (CROSSED_AVERAGES, FLAT, "20-day"),
    (RISING, SPY_DOUBLING, "SPY"),
], ids=["below 50-day", "20-day below 50-day", "lags SPY"])
def test_failing_any_one_test_blocks_and_says_which(market, closes, spy, why):
    market.update(AAPL=bars(closes), SPY=bars(spy))
    assert why in buy_rules.buy_blocked("AAPL")


@pytest.mark.parametrize("symbol", ["AAPL", "SPY"])
@pytest.mark.parametrize("history", [[], bars(RISING[:63]), bars(RISING, TODAY - timedelta(days=1))],
                         ids=["none", "too short", "stale"])
def test_bad_history_blocks(market, symbol, history):
    """No data, no buy."""
    market[symbol] = history
    assert "history" in buy_rules.buy_blocked("AAPL")


# --- The executor enforces it ---

@pytest.fixture
def broker(market, monkeypatch, tmp_path):
    fake = MagicMock(posts=[])
    fake.get.side_effect = lambda url, **k: MagicMock(
        status_code=200, json=lambda: [] if url.endswith("/orders") else
        {"qty": "90", "qty_available": "90"})

    def post(url, json=None, **kwargs):
        fake.posts.append(json)
        return MagicMock(status_code=200, json=lambda: {"id": "o1"})

    fake.post.side_effect = post
    monkeypatch.setattr(trade_executor, "requests", fake)
    monkeypatch.setattr(trade_executor, "get_account", lambda: {"equity": "100000"})
    monkeypatch.setattr(trade_executor, "get_positions", lambda: [])
    monkeypatch.setattr(trade_executor, "get_atr", lambda symbol: None)
    monkeypatch.setattr(trade_executor, "TRADES_FILE", str(tmp_path / "trades.json"))
    monkeypatch.setattr(trade_executor, "DRY_RUN", False)   # fake broker only
    return fake


def trade(side, symbol="LEN"):
    return TradeExecutor().execute_trade(symbol, 10, side, 100.0, 0, 0, "the advisors agree")


def test_len_cannot_be_bought_again(broker, market):
    """2026-10-07: bought while all three tests failed."""
    market["LEN"] = bars(FALLING)
    result = trade("buy")
    assert result["status"] == "error" and "50-day" in result["reason"]
    assert broker.posts == []


def test_dry_run_is_refused_too(broker, market, monkeypatch):
    monkeypatch.setattr(trade_executor, "DRY_RUN", True)
    market["LEN"] = bars(FALLING)
    assert trade("buy")["status"] == "error"


def test_strong_name_is_bought(broker, monkeypatch):
    import sectors
    monkeypatch.setattr(sectors, "get_sp500_sectors",
                        lambda: {"LEN": ["Consumer Discretionary", "Homebuilding"]})
    assert trade("buy")["status"] == "success"
    assert len(broker.posts) == 1


def test_a_broken_name_can_still_be_sold(broker, market):
    market["LEN"] = bars(FALLING)
    assert trade("sell")["status"] == "success"
    assert broker.posts[0]["side"] == "sell"


# --- The cycle does not ask the advisors about a name that cannot be bought ---

def candidate(symbol):
    return {"symbol": symbol, "price": 100.0, "rsi": 60.0, "momentum": 1.0}


@pytest.fixture
def cycle(market, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)   # importing main opens trading_bot.log in the cwd
    import main

    for name, value in {"get_account": {"equity": "1", "buying_power": "0"},
                        "get_positions": [], "get_bars": {}, "get_clock": {"is_open": True}, "run_holdings_review": None,
                        "get_momentum_candidates": [candidate("AAPL"), candidate("LEN")],
                        "build_force_added_candidates": [candidate("AON")]}.items():
        monkeypatch.setattr(main, name, MagicMock(return_value=value))
    bot = MagicMock(tz=None, form4_briefing=None)
    bot.head_advisor.decide.return_value = {"decision": "PASS", "shares": 0}

    def run(inject_form4=False):
        main.WealthAdvisorBot.run_analysis_cycle(bot, inject_form4)
        return [c.args[0]["symbol"] for c in bot.head_advisor.decide.call_args_list]

    run.bot = bot
    return run


def test_only_names_that_pass_reach_the_advisors(cycle, market):
    market["LEN"] = bars(FALLING)
    assert cycle() == ["AAPL"]


@pytest.mark.parametrize("closes, reached", [(FALLING, False), (RISING, True)])
def test_an_insider_buy_does_not_skip_the_rule(cycle, market, closes, reached):
    """AON, 2026-09-04."""
    cycle.bot.form4_briefing = {"qualifying_tickers": ["AON"]}
    market["AON"] = bars(closes)
    assert ("AON" in cycle(inject_form4=True)) is reached


def test_no_spy_history_means_no_buys_that_cycle(cycle, market):
    market["SPY"] = []
    assert cycle() == []


# --- What the Head Advisor is told about insider buys ---

def test_insider_buy_is_support_not_the_thesis():
    from advisors.head_advisor import HeadAdvisor
    stock = {"symbol": "AON", "price": 50.0, "rsi": 60.0, "momentum": 1.0, "volume": 2e6}
    prompt = HeadAdvisor()._build_decision_prompt(
        stock, [], {"equity": 100_000, "positions": []},
        {"ticker_note": "A director bought.", "is_force_added": True})
    assert "primary thesis" not in prompt
    assert "never the thesis" in prompt
