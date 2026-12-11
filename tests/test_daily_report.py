"""Defect 11: the daily summary leads with numbers, each with its source and time."""

import json
import os

os.environ.setdefault("OPENAI_API_KEY", "test")

from datetime import date, datetime
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest

import daily_summary

NY = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 11, 16, 30, tzinfo=NY)

HISTORY = {date(2026, 5, 8): 100_000.0, date(2026, 5, 11): 100_000.0,
           date(2026, 12, 9): 97_023.16, date(2026, 12, 10): 89_157.85}
SPY = {date(2026, 5, 8): 733.90, date(2026, 5, 11): 735.57, date(2026, 12, 9): 724.75,
       date(2026, 12, 10): 703.50, date(2026, 12, 11): 705.88}
POSITIONS = [
    {"symbol": "ACN", "qty": "183", "market_value": "42122.94", "current_price": "230.18",
     "unrealized_plpc": "-0.0312", "change_today": "-0.0100"},
    {"symbol": "LEN", "qty": "599", "market_value": "45404.20", "current_price": "75.80",
     "unrealized_plpc": "-0.3108", "change_today": "0.0265"},
]
TRADES = [
    {"timestamp": "2026-12-11T10:41:00", "side": "sell", "qty": 61, "symbol": "LEN",
     "entry_price": 75.80, "rule": "broken trend: sold into a bounce"},
    {"timestamp": "2026-12-11T11:31:00", "side": "buy", "qty": 66, "symbol": "TFC",
     "entry_price": 50.10},
    {"timestamp": "2026-12-10T10:00:00", "side": "buy", "qty": 1, "symbol": "OLD",
     "entry_price": 1.0},
]


@pytest.fixture
def robot(monkeypatch, tmp_path):
    trades = tmp_path / "trades.json"
    trades.write_text(json.dumps(TRADES))
    monkeypatch.setattr(daily_summary, "TRADES_FILE", str(trades))
    monkeypatch.setattr(daily_summary, "RULES_LIVE_DATE", date(2026, 12, 10))
    monkeypatch.setattr(daily_summary, "get_account",
                        lambda: {"equity": "89406.26", "last_equity": "89157.85"})
    monkeypatch.setattr(daily_summary, "get_positions", lambda: POSITIONS)
    monkeypatch.setattr(daily_summary, "equity_history", lambda: HISTORY)
    monkeypatch.setattr(daily_summary, "spy_closes", lambda: SPY)
    monkeypatch.setattr(daily_summary, "open_stops", lambda: {"LEN": 70.00})
    gpt = MagicMock()
    gpt.chat.completions.create.return_value.choices = [
        MagicMock(message=MagicMock(content="A quiet day."))]
    monkeypatch.setattr(daily_summary, "client", gpt)

    def run():
        path = daily_summary.run_daily_summary(now=NOW, summaries_dir=str(tmp_path))
        return open(path).read()

    run.gpt, run.path = gpt, tmp_path
    return run


# --- The numbers ---

def test_equity_with_its_source_and_time(robot):
    assert "| Equity | $89,406.26 | | | Alpaca account, 2026-12-11 16:30 ET |" in robot()


def test_today_against_spy_from_the_previous_close(robot):
    """After a weekend the old footer compared with a missing summary: +869.77%."""
    assert ("| Today | +$248.41 (+0.28%) | +0.34% | -0.06 pts | "
            "from the 2026-12-10 close |") in robot()


def test_since_the_robot_started_against_spy(robot):
    assert ("| Since 12 May 2026 | -10.59% | -4.04% | -6.56 pts | "
            "from the 2026-05-11 close |") in robot()


def test_since_the_rules_went_live_against_spy(robot):
    assert ("| Since rules live, 10 Dec 2026 | -7.85% | -2.60% | -5.25 pts | "
            "from the 2026-12-09 close |") in robot()


def test_each_position_with_its_pnl_and_distance_to_its_stop(robot):
    text = robot()
    assert "| LEN | 599 | $45,404.20 | 50.8% | -31.1% | +2.65% | $70.00 | -7.7% |" in text
    assert "| ACN | 183 | $42,122.94 | 47.1% | -3.1% | -1.00% | none | NO STOP |" in text


def test_todays_trades_with_their_rule(robot):
    text = robot()
    assert "| 10:41 | SELL | 61 | LEN | $75.80 | broken trend: sold into a bounce |" in text
    assert "| 11:31 | BUY | 66 | TFC | $50.10 | not recorded |" in text
    assert "OLD" not in text


def test_sources_are_named(robot):
    text = robot()
    for source in ["Alpaca account", "Alpaca daily equity history",
                   "SPY dividend-adjusted closes (Alpaca SIP daily bars)",
                   "Alpaca positions", "Alpaca open orders", "trades.json"]:
        assert source in text


def test_the_old_footer_is_gone(robot):
    text = robot()
    assert "April 13" not in text and "Daily gain" not in text


# --- The comment comes after the numbers, and only from them ---

def test_numbers_come_first_then_a_short_comment(robot):
    text = robot()
    assert text.index("| Equity |") < text.index("## Comment") < text.index("A quiet day.")


def test_gpt_is_given_the_numbers_and_asked_for_two_or_three_sentences(robot):
    robot()
    prompt = robot.gpt.chat.completions.create.call_args.kwargs["messages"][-1]["content"]
    assert "| Equity | $89,406.26 |" in prompt
    assert "2-3 sentences" in prompt


def test_the_summary_is_saved_when_gpt_fails(robot):
    robot.gpt.chat.completions.create.side_effect = RuntimeError("quota")
    text = robot()
    assert "| Equity | $89,406.26 |" in text
    assert "Comment unavailable: quota" in text


# --- Missing data is said, not guessed ---

def test_no_equity_history_says_unavailable(robot, monkeypatch):
    def broken():
        raise ConnectionError("history down")
    monkeypatch.setattr(daily_summary, "equity_history", broken)
    text = robot()
    assert "| Since 12 May 2026 | unavailable: history down |" in text
    assert "| Today | +$248.41 (+0.28%) |" in text


def test_no_spy_says_unavailable(robot, monkeypatch):
    def broken():
        raise ConnectionError("bars down")
    monkeypatch.setattr(daily_summary, "spy_closes", broken)
    text = robot()
    assert "| Today | +$248.41 (+0.28%) | unavailable | | from the 2026-12-10 close |" in text
    assert "SPY unavailable: bars down." in text


def test_no_open_orders_says_stops_unavailable(robot, monkeypatch):
    def broken():
        raise ConnectionError("orders down")
    monkeypatch.setattr(daily_summary, "open_stops", broken)
    assert "| LEN | 599 | $45,404.20 | 50.8% | -31.1% | +2.65% | unavailable | |" in robot()


# --- Where the inputs come from ---

def response(payload):
    r = MagicMock()
    r.json.return_value = payload
    return r


def test_equity_history_is_dated_by_new_york_close(monkeypatch):
    close = datetime(2026, 12, 10, 20, 0, tzinfo=NY).timestamp()
    zero = datetime(2026, 4, 8, 20, 0, tzinfo=NY).timestamp()
    monkeypatch.setattr(daily_summary.requests, "get", lambda *a, **k: response(
        {"timestamp": [int(zero), int(close)], "equity": [0.0, 89157.85]}))
    assert daily_summary.equity_history() == {date(2026, 12, 10): 89157.85}


def test_spy_closes_are_dividend_adjusted_sip_from_before_the_start(monkeypatch):
    seen = {}

    def get(url, headers=None, params=None, **kwargs):
        seen.update(params, url=url)
        return response({"bars": [{"t": "2026-05-11T04:00:00Z", "c": 735.57}]})

    monkeypatch.setattr(daily_summary.requests, "get", get)
    assert daily_summary.spy_closes() == {date(2026, 5, 11): 735.57}
    assert "/v2/stocks/SPY/bars" in seen["url"]
    assert seen["feed"] == "sip" and seen["adjustment"] == "all" and seen["timeframe"] == "1Day"
    assert seen["start"] < "2026-05-12"


def test_open_stops_are_the_sell_stop_orders(monkeypatch):
    orders = [{"symbol": "LEN", "side": "sell", "type": "stop", "stop_price": "70.00"},
              {"symbol": "TFC", "side": "buy", "type": "stop_limit", "stop_price": "52.00"},
              {"symbol": "ACN", "side": "sell", "type": "limit", "stop_price": None}]
    monkeypatch.setattr(daily_summary.requests, "get", lambda *a, **k: response(orders))
    assert daily_summary.open_stops() == {"LEN": 70.0}


def test_the_close_runs_the_summary(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)   # importing main opens trading_bot.log in the cwd
    import main
    run = MagicMock(return_value="summaries/2026-12-11.md")
    monkeypatch.setattr(main, "run_daily_summary", run)
    for name in ["get_account", "get_positions", "build_portfolio_context"]:
        monkeypatch.setattr(main, name, MagicMock(), raising=False)
    main.WealthAdvisorBot.run_daily_close(MagicMock())
    run.assert_called_once_with()
