"""GPT-4o is shut down in the API on 14 Jan 2027: advisors use gpt-6.2-sol, the daily comment gpt-6-luna.

Both reject max_tokens (they need max_completion_tokens), and gpt-6.2-sol rejects any
temperature but the default; checked live on 11 Dec 2026.
"""

import os

os.environ.setdefault("OPENAI_API_KEY", "test")

from datetime import datetime
from unittest.mock import MagicMock

import pytest

import config
import daily_summary
from advisors import base, form4_analyst, head_advisor
from advisors.form4_analyst import Form4Analyst
from advisors.head_advisor import HeadAdvisor
from advisors.momentum_analyst import MomentumAnalyst

STOCK = {"symbol": "LEN", "price": 77.0, "rsi": 60.0, "momentum": 1.0, "volume": 2e6,
         "sector": "Consumer Discretionary"}
BUY = {"ticker": "TFC", "company": "Truist", "insider": "A. Director", "title": "Director",
       "trade_date": "2026-12-10", "shares": 10_000, "price": 42.0, "value": 420_000,
       "owned_after": 50_000, "filing_datetime": "2026-12-10T18:00:00"}


def gpt(monkeypatch, module):
    """Replace module.client; the call fails so each caller takes its fallback."""
    fake = MagicMock()
    fake.chat.completions.create.side_effect = RuntimeError("offline")
    monkeypatch.setattr(module, "client", fake)
    return fake.chat.completions.create


def advisor_call(monkeypatch):
    create = gpt(monkeypatch, base)
    MomentumAnalyst().analyze(STOCK, {"positions": []})
    return create.call_args.kwargs


def head_call(monkeypatch):
    create = gpt(monkeypatch, head_advisor)
    HeadAdvisor().decide(STOCK, [], {"positions": []})
    return create.call_args.kwargs


def form4_call(monkeypatch):
    create = gpt(monkeypatch, form4_analyst)
    analyst = Form4Analyst()
    monkeypatch.setattr(analyst, "_save_briefing", lambda *a: "")
    analyst.generate_briefing([BUY], datetime(2026, 12, 11))
    return create.call_args.kwargs


ADVISOR_CALLS = [advisor_call, head_call, form4_call]


def test_the_models():
    assert config.OPENAI_MODEL == "gpt-6.2-sol"
    assert config.SUMMARY_MODEL == "gpt-6-luna"


@pytest.mark.parametrize("call", ADVISOR_CALLS)
def test_advisors_use_sol_with_settings_it_accepts(monkeypatch, call):
    kwargs = call(monkeypatch)
    assert kwargs["model"] == "gpt-6.2-sol"
    assert kwargs["reasoning_effort"] == "low"
    assert "max_tokens" not in kwargs and kwargs["max_completion_tokens"] > 0
    assert "temperature" not in kwargs


@pytest.mark.parametrize("call, limit", list(zip(ADVISOR_CALLS, [300, 400, 2000])))
def test_advisors_keep_their_output_limits(monkeypatch, call, limit):
    assert call(monkeypatch)["max_completion_tokens"] == limit


def test_form4_still_asks_for_json(monkeypatch):
    assert form4_call(monkeypatch)["response_format"] == {"type": "json_object"}


def test_the_daily_comment_uses_luna_without_reasoning(monkeypatch):
    create = gpt(monkeypatch, daily_summary)
    assert daily_summary.comment("| Equity | $1 |") == "Comment unavailable: offline"
    kwargs = create.call_args.kwargs
    assert kwargs["model"] == "gpt-6-luna"
    assert kwargs["reasoning_effort"] == "none"     # Luna takes a temperature only without reasoning
    assert kwargs["temperature"] == config.OPENAI_TEMPERATURE
    assert "max_tokens" not in kwargs and kwargs["max_completion_tokens"] == 200
