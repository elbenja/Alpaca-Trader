"""Defect 8: one symbol with bad bars must not stop the cycle, and closed days are skipped."""

import os

os.environ.setdefault("OPENAI_API_KEY", "test")

from unittest.mock import MagicMock

import pytest

import market_data


def bar(c, v=2_000_000):
    return {"c": c, "v": v}


GOOD = [bar(100 + i * 0.5) for i in range(30)]       # rising: passes the pre-filter
NO_VOLUME = [{"c": 100 + i} for i in range(30)]      # a bar without "v"
NO_CLOSE = [{"c": None, "v": 2_000_000}] * 30


def response(payload):
    r = MagicMock()
    r.json.return_value = payload
    return r


# --- Fetching ---

def test_null_bars_come_back_as_an_empty_list(monkeypatch):
    """What Alpaca sends on a closed day or just after the open: "bars": null."""
    monkeypatch.setattr(market_data.requests, "get",
                        lambda *a, **k: response({"bars": None, "symbol": "BRK.B"}))
    assert market_data.get_bars(["BRK.B"]) == {"BRK.B": []}


# --- Pre-filter and force-add ---

def test_bad_symbols_are_skipped_and_the_rest_kept():
    data = {"BRK.B": None, "AAPL": GOOD, "XYZ": NO_VOLUME, "ZZZ": NO_CLOSE}
    assert [c["symbol"] for c in market_data.get_momentum_candidates(data)] == ["AAPL"]


def test_bad_force_added_symbols_are_skipped(monkeypatch):
    monkeypatch.setattr(market_data, "get_bars", lambda *a, **k:
                        {"AON": None, "TSN": NO_VOLUME, "UBER": GOOD})
    assert [c["symbol"] for c in market_data.build_force_added_candidates(
        ["AON", "TSN", "UBER"])] == ["UBER"]


# --- The cycle ---

@pytest.fixture
def cycle(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)   # importing main opens trading_bot.log in the cwd
    import main

    for name, value in {"get_account": {"equity": "1", "buying_power": "0"},
                        "get_positions": [], "run_holdings_review": None,
                        "get_bars": {"BRK.B": None, "AAPL": GOOD, "XYZ": NO_VOLUME},
                        "get_clock": {"is_open": True},
                        "buy_blocked": "", "daily_trend": None}.items():
        monkeypatch.setattr(main, name, MagicMock(return_value=value))
    bot = MagicMock(tz=None, form4_briefing=None)
    bot.head_advisor.decide.return_value = {"decision": "PASS", "shares": 0}

    def run():
        main.WealthAdvisorBot.run_analysis_cycle(bot, False)
        return [c.args[0]["symbol"] for c in bot.head_advisor.decide.call_args_list]

    run.main = main
    return run


def test_one_bad_symbol_does_not_stop_the_cycle(cycle, caplog):
    """The crash of 8 Dec 2026, 09:40 ET: "object of type 'NoneType' has no len()"."""
    assert cycle() == ["AAPL"]
    assert "Cycle failed" not in caplog.text


def test_closed_market_is_skipped_before_fetching_anything(cycle, caplog):
    """19 of the 25 crashes were on weekends or Thanksgiving."""
    caplog.set_level("INFO")
    cycle.main.get_clock.return_value = {"is_open": False}
    assert cycle() == []
    cycle.main.get_bars.assert_not_called()
    cycle.main.run_holdings_review.assert_not_called()
    assert "market is closed" in caplog.text


def test_no_clock_means_no_trading(cycle):
    cycle.main.get_clock.side_effect = ConnectionError("clock unreachable")
    assert cycle() == []
    cycle.main.get_bars.assert_not_called()
