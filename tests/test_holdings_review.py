"""Defect 4: every holding is checked against the exit rules every cycle. Alpaca is faked."""

import os

os.environ.setdefault("OPENAI_API_KEY", "test")

import logging
from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest

import holdings_review as hr

LIVE = date(2026, 12, 11)    # the rules-live date: the 5-session clock starts here


def bars(closes, last=LIVE - timedelta(days=1)):
    """Daily bars ending on `last` (calendar days are fine for these tests)."""
    n = len(closes)
    return [{"t": (last - timedelta(days=n - 1 - i)).isoformat() + "T05:00:00Z", "c": c}
            for i, c in enumerate(closes)]


RISING = [100.0 + i for i in range(120)]            # passes all three trend tests
FALLING = [220.0 - i for i in range(120)]           # fails all three
FLAT_SPY = [100.0] * 120


def pos(qty=90, value=9_000, pl=0.0, today=0.0, symbol="TSLA"):
    return {"symbol": symbol, "qty": str(qty), "market_value": str(value),
            "current_price": str(value / qty), "unrealized_plpc": str(pl),
            "change_today": str(today)}


def review(position, closes=RISING, spy=FLAT_SPY, last=LIVE - timedelta(days=1),
           trims=0, last_hour=False, equity=100_000):
    return hr.review_position(position, equity, bars(closes, last), bars(spy, last),
                              trims, last_hour, LIVE)


def qty_rule(result):
    return result and result[:2]


# --- A holding that keeps every rule is left alone ---

def test_healthy_holding_is_kept():
    assert review(pos()) is None


# --- Broken trend: sell all into a bounce, or after 5 sessions ---

def test_broken_name_sells_into_an_up_day_near_the_close():
    """LEN and AMD, 2026-12-11."""
    assert qty_rule(review(pos(today=0.028), FALLING, last_hour=True)) == (90, "broken_trend")


@pytest.mark.parametrize("today, last_hour", [(0.028, False), (-0.01, True), (0.0, True)],
                         ids=["up but midday", "down day", "flat day"])
def test_broken_name_waits_for_the_bounce(today, last_hour):
    assert review(pos(today=today), FALLING, last_hour=last_hour) is None


def test_broken_name_is_sold_after_five_sessions_without_a_bounce():
    four, five = LIVE + timedelta(days=3), LIVE + timedelta(days=4)
    assert review(pos(today=-0.01), FALLING, last=four) is None
    assert qty_rule(review(pos(today=-0.01), FALLING, last=five)) == (90, "broken_trend")


def test_sessions_before_the_rules_went_live_do_not_count():
    """AMD had already failed for 29 sessions on 2026-12-11."""
    assert review(pos(today=-0.01), FALLING) is None


def test_a_recovery_restarts_the_count():
    closes = RISING[:-3] + [150.0, 219.0, 150.0]        # broke, recovered, broke again
    assert review(pos(today=-0.01), closes, last=LIVE + timedelta(days=30)) is None


@pytest.mark.parametrize("closes, spy", [
    (RISING[:-1] + [150.0], [220.0 - i for i in range(120)]),        # under the 50-day
    ([200.0] * 70 + [180.0] * 30 + [100.0] * 19 + [300.0], FLAT_SPY),  # 20-day under 50-day
    (RISING, [10.0 * 1.02 ** i for i in range(120)]),                # SPY did better
], ids=["below 50-day", "20-day below 50-day", "lags SPY"])
def test_failing_any_one_trend_test_is_broken(closes, spy):
    result = review(pos(today=0.01), closes, spy, last_hour=True)
    assert qty_rule(result) == (90, "broken_trend")


# --- Trims: a third at +10%, a third at +20% ---

@pytest.mark.parametrize("pl, trims, expected", [
    (0.099, 0, None),
    (0.10, 0, (30, "trim")),
    (0.15, 1, None),           # first third already sold
    (0.20, 1, (45, "trim")),   # 90 left here: half of what is left is the second third
    (0.25, 0, (30, "trim")),   # past both levels: one third now, the next one next cycle
    (0.50, 2, None),
])
def test_trims(pl, trims, expected):
    assert qty_rule(review(pos(pl=pl), trims=trims)) == expected


def test_a_broken_name_waiting_for_a_bounce_is_not_trimmed_or_capped():
    """LEN, 2026-12-11: 51% of equity, but it sells into the bounce, not before."""
    assert review(pos(value=45_000, pl=0.30, today=0.01), FALLING) is None


def test_broken_trend_wins_over_a_trim():
    result = review(pos(pl=0.30, today=0.01), FALLING, last_hour=True)
    assert qty_rule(result) == (90, "broken_trend")


# --- The 20-day exit: only what is left after both trims ---

TWO_BELOW_20 = RISING[:-2] + [205.0, 205.0]     # under the 20-day, still over the 50-day
ONE_BELOW_20 = RISING[:-1] + [205.0]
BACK_ABOVE_20 = RISING[:-2] + [205.0, 219.0]


@pytest.mark.parametrize("closes, trims, expected", [
    (TWO_BELOW_20, 2, (90, "runner")),
    (ONE_BELOW_20, 2, None),
    (BACK_ABOVE_20, 2, None),
    (TWO_BELOW_20, 1, None),       # WMT and BRK.B, 2026-12-11: kept
    (TWO_BELOW_20, 0, None),
])
def test_twenty_day_exit_is_only_for_the_runner(closes, trims, expected):
    assert qty_rule(review(pos(pl=0.05), closes, trims=trims)) == expected


# --- The 15% cap ---

@pytest.mark.parametrize("value, expected", [
    (15_900, None),                 # within a point of the cap: no dust sales
    (45_000, (60, "name_cap")),     # 45%: 90 shares at $500, keep 30
])
def test_oversized_name_is_cut_to_15_percent(value, expected):
    assert qty_rule(review(pos(value=value))) == expected


def test_trim_and_cap_together_sell_the_larger():
    """BRK.B, 2026-12-11: 13 for the trim, 16 for the cap."""
    result = review(pos(qty=40, value=22_553, pl=0.111), equity=91_247)
    assert qty_rule(result) == (16, "trim")


# --- Never guess ---

def test_short_is_never_traded():
    assert review(pos(qty=-1716, value=-48_000, today=0.01), FALLING, last_hour=True) is None


@pytest.mark.parametrize("n", [0, 63])
def test_too_little_history_raises_instead_of_selling(n):
    with pytest.raises(ValueError):
        review(pos(today=0.01), FALLING[:n], FLAT_SPY[:n], last_hour=True)


def test_stale_history_raises_instead_of_selling():
    """The holding's last bar must be from the same day as SPY's."""
    stale = bars(FALLING, LIVE - timedelta(days=2))
    with pytest.raises(ValueError):
        hr.review_position(pos(today=0.01), 100_000, stale, bars(FLAT_SPY), 0, True, LIVE)


# --- Counting trims from the trade log ---

def test_trims_are_counted_since_the_last_buy():
    log = [{"symbol": "TSLA", "side": "buy"},
           {"symbol": "TSLA", "side": "sell", "rule": "trim"},
           {"symbol": "TSLA", "side": "sell", "rule": "broken_trend"},
           {"symbol": "TSLA", "side": "buy"},
           {"symbol": "TSLA", "side": "sell", "rule": "trim"},
           {"symbol": "AMD", "side": "sell", "rule": "trim"},
           {"symbol": "TSLA", "side": "sell", "rule": "name_cap"},
           {"symbol": "TSLA", "side": "sell"}]
    assert hr.trims_taken("TSLA", log) == 1
    assert hr.trims_taken("UBER", log) == 0


# --- The pass over the account ---

CLOCK = {"is_open": True, "timestamp": "2026-12-11T15:20:00.123456789-05:00",
         "next_close": "2026-12-11T16:00:00-05:00"}


@pytest.fixture
def account(monkeypatch):
    fake = MagicMock(positions=[pos(symbol="LEN", today=0.02), pos(symbol="WMT")],
                     clock=dict(CLOCK),
                     history={"LEN": bars(FALLING), "WMT": bars(RISING), "SPY": bars(FLAT_SPY)})
    monkeypatch.setattr(hr, "RULES_LIVE_DATE", LIVE)
    monkeypatch.setattr(hr, "get_clock", lambda: fake.clock)
    monkeypatch.setattr(hr, "get_positions", lambda: fake.positions)
    monkeypatch.setattr(hr, "get_account", lambda: {"equity": "100000"})
    monkeypatch.setattr(hr, "get_daily_bars", lambda symbol: fake.history[symbol])
    fake.executor.trades_log = []
    return fake


def sold(account):
    return [c.kwargs["symbol"] for c in account.executor.execute_trade.call_args_list]


def test_review_sells_what_the_rules_say(account):
    hr.run_holdings_review(account.executor)

    call = account.executor.execute_trade.call_args.kwargs
    assert sold(account) == ["LEN"]
    assert (call["side"], call["qty"], call["rule"]) == ("sell", 90, "broken_trend")


def test_the_bounce_rule_waits_for_the_last_hour(account):
    account.clock["timestamp"] = "2026-12-11T14:59:00-05:00"
    hr.run_holdings_review(account.executor)
    assert sold(account) == []


def test_half_days_use_the_real_close(account):
    account.clock.update(timestamp="2026-12-24T12:10:00-05:00",
                         next_close="2026-12-24T13:00:00-05:00")
    hr.run_holdings_review(account.executor)
    assert sold(account) == ["LEN"]


def test_nothing_is_sold_when_the_market_is_closed(account):
    """The robot has run 17 cycles on weekends."""
    account.clock["is_open"] = False
    hr.run_holdings_review(account.executor)
    assert sold(account) == []


def test_one_bad_symbol_does_not_stop_the_review(account, caplog):
    account.positions.insert(0, pos(symbol="BAD", today=0.02))
    account.history["BAD"] = []
    with caplog.at_level(logging.ERROR):
        hr.run_holdings_review(account.executor)
    assert sold(account) == ["LEN"] and "BAD" in caplog.text


def test_nothing_is_sold_without_spy_history(account, caplog):
    account.history["SPY"] = []
    with caplog.at_level(logging.ERROR):
        hr.run_holdings_review(account.executor)
    assert sold(account) == []


# --- Wiring ---

@pytest.fixture
def cycle(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)   # importing main opens trading_bot.log in the cwd
    import main

    for name, value in {"get_account": {"equity": "1", "buying_power": "0"},
                        "get_positions": [], "get_bars": {}, "get_clock": {"is_open": True}, "get_momentum_candidates": [],
                        "buy_blocked": "", "daily_trend": None}.items():
        monkeypatch.setattr(main, name, MagicMock(return_value=value))
    monkeypatch.setattr(main, "run_holdings_review", MagicMock())
    bot = MagicMock(tz=None, form4_briefing=None)
    return main, bot


def test_review_runs_even_with_no_buy_candidates(cycle):
    main, bot = cycle
    main.WealthAdvisorBot.run_analysis_cycle(bot)
    main.run_holdings_review.assert_called_once_with(bot.executor)


def test_a_failing_review_does_not_stop_the_cycle(cycle):
    main, bot = cycle
    main.run_holdings_review.side_effect = RuntimeError("boom")
    main.WealthAdvisorBot.run_analysis_cycle(bot)
    main.get_momentum_candidates.assert_called_once()


@pytest.mark.parametrize("decision, executes", [("BUY", True), ("SELL", False)])
def test_exits_come_from_the_rules_not_the_head_advisor(cycle, decision, executes):
    """The Head Advisor only sees strong names, so its sells are always of strength."""
    main, bot = cycle
    main.get_momentum_candidates.return_value = [
        {"symbol": "AMD", "price": 400.0, "rsi": 90.0, "momentum": 2.0}]
    bot.head_advisor.decide.return_value = {"symbol": "AMD", "decision": decision, "shares": 5}
    main.WealthAdvisorBot.run_analysis_cycle(bot)
    assert bot._execute_decision.called is executes


def test_sell_record_carries_its_rule(monkeypatch, tmp_path):
    import trade_executor
    fake = MagicMock()
    fake.get.side_effect = lambda url, **k: MagicMock(
        status_code=200, json=lambda: [] if url.endswith("/orders") else
        {"qty": "90", "qty_available": "90"})
    fake.post.return_value = MagicMock(status_code=200, json=lambda: {"id": "o1"})
    monkeypatch.setattr(trade_executor, "requests", fake)
    monkeypatch.setattr(trade_executor, "TRADES_FILE", str(tmp_path / "trades.json"))
    monkeypatch.setattr(trade_executor, "DRY_RUN", False)   # fake broker only
    executor = trade_executor.TradeExecutor()

    executor.execute_trade("TSLA", 30, "sell", 100.0, 0, 0, "up 10%", rule="trim")

    assert executor.trades_log[-1]["rule"] == "trim"
