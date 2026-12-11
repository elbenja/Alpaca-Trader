"""Defect 11: closed trades are priced from all their sell fills, matched by quantity."""

import json
import os

os.environ.setdefault("OPENAI_API_KEY", "test")

from unittest.mock import MagicMock

import pytest

import performance_tracker


def entry(symbol, qty, price, day):
    return {"order_id": f"{symbol}-{day}", "symbol": symbol, "side": "buy", "qty": qty,
            "entry_price": price, "entry_date": day, "advisor_votes": {}, "status": "open",
            "exit_price": None, "exit_date": None, "pnl_pct": None, "outcome": None}


def fill(symbol, qty, price, day, side="sell", n=[0]):
    n[0] += 1
    return {"id": f"{day}::{n[0]:05d}", "symbol": symbol, "side": side, "qty": str(qty),
            "price": str(price), "transaction_time": f"{day}T15:00:00Z", "type": "fill"}


@pytest.fixture
def alpaca(monkeypatch, tmp_path):
    log = tmp_path / "performance_log.json"
    monkeypatch.setattr(performance_tracker, "PERFORMANCE_LOG_FILE", str(log))
    monkeypatch.setattr(performance_tracker, "get_positions", lambda: alpaca.held)
    requests_seen = []

    def get(url, headers=None, params=None, **kwargs):
        requests_seen.append(dict(params))
        after = params.get("page_token")
        fills = alpaca.fills
        start = next((i + 1 for i, f in enumerate(fills) if f["id"] == after), 0)
        r = MagicMock()
        r.json.return_value = fills[start:start + params["page_size"]]
        return r

    monkeypatch.setattr(performance_tracker.requests, "get", get)

    def run(entries):
        log.write_text(json.dumps(entries))
        closed = performance_tracker.sync_closed_trades()
        return closed, {e["order_id"]: e for e in json.loads(log.read_text())}

    alpaca.held, alpaca.fills, alpaca.requests, alpaca.run = [], [], requests_seen, run
    return alpaca


def test_partial_fills_are_averaged_by_quantity(alpaca):
    """INTC, 2026-09-02: one sell came back as five partial fills."""
    alpaca.fills = [fill("INTC", 27, 20, "2026-09-02"), fill("INTC", 24, 21, "2026-09-02"),
                    fill("INTC", 55, 22, "2026-09-02"), fill("INTC", 23, 23, "2026-09-02"),
                    fill("INTC", 7, 24, "2026-09-02")]
    closed, log = alpaca.run([entry("INTC", 136, 30.0, "2026-08-01")])
    exit_price = (27 * 20 + 24 * 21 + 55 * 22 + 23 * 23 + 7 * 24) / 136
    assert closed == 1
    assert log["INTC-2026-08-01"]["exit_price"] == pytest.approx(exit_price, abs=0.01)
    assert log["INTC-2026-08-01"]["pnl_pct"] == pytest.approx((exit_price / 30 - 1) * 100, abs=0.01)
    assert log["INTC-2026-08-01"]["outcome"] == "loss"


def test_trims_and_the_final_sale_make_one_exit(alpaca):
    alpaca.fills = [fill("ADP", 30, 110, "2026-08-10"), fill("ADP", 30, 120, "2026-08-15"),
                    fill("ADP", 30, 105, "2026-08-20")]
    _, log = alpaca.run([entry("ADP", 90, 100.0, "2026-08-01")])
    assert log["ADP-2026-08-01"]["exit_price"] == pytest.approx(111.67, abs=0.01)
    assert log["ADP-2026-08-01"]["exit_date"] == "2026-08-20"
    assert log["ADP-2026-08-01"]["outcome"] == "win"


def test_two_buys_of_one_name_are_closed_oldest_first_by_quantity(alpaca):
    alpaca.fills = [fill("MU", 30, 15, "2026-09-01"), fill("MU", 70, 25, "2026-09-02")]
    _, log = alpaca.run([entry("MU", 60, 20.0, "2026-08-02"), entry("MU", 40, 10.0, "2026-08-01")])
    assert log["MU-2026-08-01"]["exit_price"] == pytest.approx(17.5)      # 30 @ 15 + 10 @ 25
    assert log["MU-2026-08-02"]["exit_price"] == pytest.approx(25.0)      # 60 @ 25


def test_an_entry_is_not_closed_on_part_of_its_shares(alpaca):
    alpaca.fills = [fill("TSN", 100, 50, "2026-09-29")]
    closed, log = alpaca.run([entry("TSN", 283, 60.0, "2026-09-01")])
    assert closed == 0
    assert log["TSN-2026-09-01"]["status"] == "open"


def test_short_sales_and_other_names_are_not_exits(alpaca):
    alpaca.fills = [fill("PFE", 100, 25, "2026-09-11", side="sell_short"),
                    fill("AON", 100, 300, "2026-09-11")]
    closed, log = alpaca.run([entry("PFE", 100, 30.0, "2026-09-01")])
    assert closed == 0
    assert log["PFE-2026-09-01"]["status"] == "open"


def test_fills_past_the_first_page_are_read(alpaca):
    """The first page held exactly 100 fills on 11 Dec 2026; later sells were never seen."""
    alpaca.fills = [fill("NVDA", 1, 100, "2026-09-01") for _ in range(100)]
    alpaca.fills += [fill("AVGO", 73, 300, "2026-10-06")]
    closed, log = alpaca.run([entry("AVGO", 73, 280.0, "2026-09-15")])
    assert closed == 1
    assert log["AVGO-2026-09-15"]["exit_price"] == 300.0
    assert alpaca.requests[1]["page_token"] == alpaca.fills[99]["id"]


def test_a_held_name_stays_open(alpaca):
    alpaca.held = [{"symbol": "LEN"}]
    alpaca.fills = [fill("LEN", 200, 120, "2026-10-20")]
    closed, log = alpaca.run([entry("LEN", 599, 110.0, "2026-10-07")])
    assert closed == 0
    assert log["LEN-2026-10-07"]["status"] == "open"
