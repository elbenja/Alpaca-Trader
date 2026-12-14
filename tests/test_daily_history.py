"""Defect 7: the advisors judge the trend on daily bars, not two days of 15-minute bars."""

import os

os.environ.setdefault("OPENAI_API_KEY", "test")

from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest

import buy_rules
import trend
from market_data import calculate_rsi

TODAY = date(2026, 12, 10)


def bars(closes, last=TODAY):
    n = len(closes)
    return [{"t": (last - timedelta(days=n - 1 - i)).isoformat() + "T05:00:00Z", "c": c,
             "v": 5e6}
            for i, c in enumerate(closes)]


RISING = [100.0 + i for i in range(120)]          # last close 219
FLAT = [100.0] * 120
SPY_UP_10 = [100.0] * 57 + [110.0] * 63           # +10% over the last 63 sessions


# --- The numbers ---

def test_daily_facts_from_daily_closes():
    facts = trend.daily_facts(bars(RISING), bars(SPY_UP_10))
    assert facts["date"] == "2026-12-10"
    assert facts["close"] == 219.0
    assert facts["avg20"] == pytest.approx(209.5)                 # mean of 200..219
    assert facts["avg50"] == pytest.approx(194.5)                 # mean of 170..219
    assert facts["above20_pct"] == pytest.approx((219 / 209.5 - 1) * 100)
    assert facts["return5_pct"] == pytest.approx((219 / 214 - 1) * 100)
    assert facts["return3m_pct"] == pytest.approx((219 / 156 - 1) * 100)
    assert facts["spy3m_pct"] == pytest.approx(10.0)
    assert facts["rsi"] == pytest.approx(calculate_rsi(bars(RISING)))


def test_daily_rsi_covers_14_days():
    # The last 14 days: 10 up a dollar, then 4 down a dollar -> 100 - 100 / (1 + 10/4)
    closes = [100.0] * 105 + [100.0 + i for i in range(11)] + [109.0, 108.0, 107.0, 106.0]
    assert trend.daily_facts(bars(closes), bars(FLAT))["rsi"] == pytest.approx(71.43, abs=0.01)


@pytest.mark.parametrize("closes, spy", [(RISING[:40], FLAT), (RISING, [])],
                         ids=["short history", "no SPY"])
def test_no_facts_without_enough_history(closes, spy):
    assert trend.daily_facts(bars(closes), bars(spy) if spy else []) is None


# --- What the advisors are told ---

STOCK = {"symbol": "V", "price": 220.0, "rsi": 61.0, "momentum": 0.8, "volume": 2e6,
         "bars": [{"c": 219.0 + i / 10} for i in range(20)]}
CONTEXT = {"equity": 100_000, "positions": []}


def with_daily():
    return dict(STOCK, daily=trend.daily_facts(bars(RISING), bars(SPY_UP_10)))


def advisor_message(stock):
    from advisors.momentum_analyst import MomentumAnalyst
    return MomentumAnalyst()._build_user_message(stock, CONTEXT)


def head_prompt(stock):
    from advisors.head_advisor import HeadAdvisor
    return HeadAdvisor()._build_decision_prompt(stock, [], CONTEXT)


@pytest.mark.parametrize("build", [advisor_message, head_prompt], ids=["advisors", "head"])
def test_daily_trend_is_shown_with_source_and_date(build):
    text = build(with_daily())
    assert "Alpaca SIP daily bars, close of 2026-12-10" in text
    for line in ["20-day average: $209.50", "50-day average: $194.50",
                 "Distance from 20-day average: +4.5%", "5-session return: +2.3%",
                 "3-month return: +40.4% vs SPY +10.0%", "RSI (14 days): 100.0"]:
        assert line in text


@pytest.mark.parametrize("build", [advisor_message, head_prompt], ids=["advisors", "head"])
def test_missing_daily_trend_is_said_not_guessed(build):
    assert "Daily trend: unavailable" in build(STOCK)


@pytest.mark.parametrize("build", [advisor_message, head_prompt], ids=["advisors", "head"])
def test_intraday_numbers_say_they_are_15_minute(build):
    text = build(with_daily())
    assert "RSI (14 × 15-minute bars)" in text
    assert "Momentum (5 × 15-minute bars)" in text


def test_sentiment_analyst_gets_the_daily_trend_too(monkeypatch):
    from advisors import sentiment_analyst
    monkeypatch.setattr(sentiment_analyst, "describe", lambda symbol, sector: "context")
    text = sentiment_analyst.SentimentAnalyst()._build_user_message(with_daily(), CONTEXT)
    assert "Alpaca SIP daily bars" in text


def test_momentum_analyst_judges_trend_on_daily_bars():
    from advisors.momentum_analyst import SYSTEM_PROMPT
    assert "Daily Trend" in SYSTEM_PROMPT
    assert "entry timing" in SYSTEM_PROMPT


# --- The cycle hands the daily trend to every advisor ---

@pytest.fixture
def cycle(monkeypatch, tmp_path):
    history = {"SPY": bars(SPY_UP_10)}
    monkeypatch.setattr(buy_rules, "get_daily_bars", lambda s: history.get(s, bars(RISING)))
    monkeypatch.setattr(buy_rules, "get_vix", lambda: (20.0, "2026-12-10"))
    monkeypatch.setattr(buy_rules, "next_earnings", lambda symbol, sessions: None)
    monkeypatch.chdir(tmp_path)   # importing main opens trading_bot.log in the cwd
    import main

    for name, value in {"get_account": {"equity": "1", "buying_power": "0"},
                        "get_positions": [], "get_bars": {}, "get_clock": {"is_open": True}, "run_holdings_review": None,
                        "get_momentum_candidates": [dict(STOCK)]}.items():
        monkeypatch.setattr(main, name, MagicMock(return_value=value))
    bot = MagicMock(tz=None, form4_briefing=None)
    bot.head_advisor.decide.return_value = {"decision": "PASS", "shares": 0}
    main.WealthAdvisorBot.run_analysis_cycle(bot, False)
    return bot


def test_every_advisor_receives_the_daily_trend(cycle):
    expected = trend.daily_facts(bars(RISING), bars(SPY_UP_10))
    for advisor in [cycle.momentum_analyst, cycle.sentiment_analyst,
                    cycle.risk_manager, cycle.portfolio_strategist]:
        assert advisor.analyze.call_args.args[0]["daily"] == expected
    assert cycle.head_advisor.decide.call_args.args[0]["daily"] == expected
