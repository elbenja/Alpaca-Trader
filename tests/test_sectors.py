"""Defect 10: names outside SECTOR_MAP get their real sector, so the 40% sector cap holds."""

import importlib
import json
import os

os.environ.setdefault("OPENAI_API_KEY", "test")

import pytest

import form4_fetcher
import market_context

# GICS (sector, sub-industry) from Wikipedia's S&P 500 table, 11 Dec 2026
GICS = {
    "ACN": ["Information Technology", "IT Consulting & Other Services"],
    "LEN": ["Consumer Discretionary", "Homebuilding"],
    "TFC": ["Financials", "Diversified Banks"],
    "AON": ["Financials", "Insurance Brokers"],
    "UBER": ["Industrials", "Passenger Ground Transportation"],
    "PFE": ["Health Care", "Pharmaceuticals"],
    "KLAC": ["Information Technology", "Semiconductor Materials & Equipment"],
    "XOM": ["Energy", "Integrated Oil & Gas"],
    "GOOGL": ["Communication Services", "Interactive Media & Services"],
    "NVDA": ["Information Technology", "Semiconductors"],
}


@pytest.fixture
def sectors(monkeypatch):
    module = importlib.import_module("sectors")
    monkeypatch.setattr(module, "get_sp500_sectors", lambda: GICS)
    return module


# --- Where a sector comes from ---

@pytest.mark.parametrize("symbol, sector", [("NVDA", "Semiconductors"), ("GOOGL", "Technology")])
def test_the_hand_made_map_comes_first(sectors, symbol, sector):
    assert sectors.sector_of(symbol) == sector


@pytest.mark.parametrize("symbol, sector", [
    ("ACN", "Technology"), ("LEN", "Consumer Discretionary"), ("TFC", "Financials"),
    ("AON", "Financials"), ("UBER", "Industrials"), ("PFE", "Healthcare"),
    ("KLAC", "Semiconductors"), ("XOM", "Energy"),
])
def test_other_names_use_their_gics_sector_in_the_maps_words(sectors, symbol, sector):
    assert sectors.sector_of(symbol) == sector


def test_a_name_outside_the_sp500_is_unknown(sectors):
    assert sectors.sector_of("ZZZZ") == "Unknown"


def test_no_sp500_list_means_unknown(sectors, monkeypatch):
    monkeypatch.setattr(sectors, "get_sp500_sectors", lambda: {})
    assert sectors.sector_of("TFC") == "Unknown"


# --- The cap ---

def pos(symbol, value):
    return {"symbol": symbol, "qty": "1", "market_value": str(value)}


def test_a_form4_name_counts_against_its_real_sector(sectors):
    """TFC, 2026-10-30: bought as "Unknown" next to other Financials."""
    from sizing import starter_shares
    assert starter_shares("TFC", 50.0, 100_000, [pos("JPM", 32_500)])[0] == 150
    qty, reason = starter_shares("TFC", 50.0, 100_000, [pos("JPM", 32_600)])
    assert qty == 0 and "Financials" in reason


def test_a_held_form4_name_counts_too(sectors):
    from sizing import starter_shares
    qty, reason = starter_shares("JPM", 50.0, 100_000, [pos("TFC", 32_600)])
    assert qty == 0 and "Financials" in reason


def test_a_name_with_no_known_sector_is_not_bought(sectors):
    from sizing import starter_shares
    qty, reason = starter_shares("ZZZZ", 50.0, 100_000, [])
    assert qty == 0 and reason == "sector of ZZZZ is unknown"


# --- What the advisors see ---

def test_force_added_names_carry_their_sector(sectors, monkeypatch):
    import market_data
    rising = [{"c": 100 + i * 0.5, "v": 2e6} for i in range(30)]
    monkeypatch.setattr(market_data, "get_bars", lambda *a, **k: {"TFC": rising})
    assert market_data.build_force_added_candidates(["TFC"])[0]["sector"] == "Financials"


def test_screened_names_carry_their_sector(sectors):
    import market_data
    rising = [{"c": 100 + i * 0.5, "v": 2e6} for i in range(30)]
    assert market_data.get_momentum_candidates({"ACN": rising})[0]["sector"] == "Technology"


def test_portfolio_exposure_uses_real_sectors(sectors):
    import market_data
    context = market_data.build_portfolio_context(
        {"equity": "100000", "cash": "0", "buying_power": "0"},
        [pos("TFC", 40_000), pos("LEN", 50_000)])
    assert set(context["sector_exposure"]) == {"Financials", "Consumer Discretionary"}


@pytest.mark.parametrize("sector, etf", [("Energy", "XLE"), ("Materials", "XLB"),
                                         ("Utilities", "XLU"), ("Real Estate", "XLRE")])
def test_every_gics_sector_has_an_etf(sector, etf):
    assert market_context.SECTOR_ETFS[sector] == etf


# --- The S&P 500 list keeps the sectors ---

TABLE = """<table id="constituents"><tr><th>Symbol</th><th>Security</th><th>GICS Sector</th>
<th>GICS Sub-Industry</th></tr>
<tr><td>TFC</td><td>Truist</td><td>Financials</td><td>Diversified Banks</td></tr>
<tr><td>KLAC</td><td>KLA</td><td>Information Technology</td>
<td>Semiconductor Materials &amp; Equipment</td></tr></table>"""


@pytest.fixture
def wikipedia(monkeypatch, tmp_path):
    cache = tmp_path / "sp500_cache.json"
    monkeypatch.setattr(form4_fetcher, "SP500_CACHE_PATH", str(cache))
    calls = []

    class Response:
        text = TABLE

        def raise_for_status(self):
            pass

    def get(*a, **k):
        calls.append(a)
        return Response()

    monkeypatch.setattr(form4_fetcher.requests, "get", get)
    return cache, calls


def test_sectors_are_read_from_the_constituents_table(wikipedia):
    assert form4_fetcher.get_sp500_sectors() == {
        "TFC": ["Financials", "Diversified Banks"],
        "KLAC": ["Information Technology", "Semiconductor Materials & Equipment"]}
    assert form4_fetcher.get_sp500_tickers() == {"TFC", "KLAC"}


def test_an_old_cache_without_sectors_is_refetched(wikipedia):
    cache, calls = wikipedia
    cache.write_text(json.dumps({"tickers": ["TFC"], "fetched_at": "2026-12-05"}))
    assert form4_fetcher.get_sp500_sectors()["TFC"] == ["Financials", "Diversified Banks"]
    assert len(calls) == 1
    assert "sectors" in json.loads(cache.read_text())


def test_a_fresh_cache_is_not_refetched(wikipedia):
    cache, calls = wikipedia
    form4_fetcher.get_sp500_sectors()
    form4_fetcher.get_sp500_sectors()
    assert len(calls) == 1


def test_the_previous_list_is_used_when_wikipedia_is_down(wikipedia, monkeypatch):
    cache, calls = wikipedia
    cache.write_text(json.dumps({"tickers": ["TFC"], "sectors": {"TFC": ["Financials", "x"]},
                                 "fetched_at": "2026-11-01"}))
    os.utime(cache, (0, 0))                                    # older than 7 days
    monkeypatch.setattr(form4_fetcher, "_fetch_sp500_from_wikipedia", lambda: {})
    assert form4_fetcher.get_sp500_sectors() == {"TFC": ["Financials", "x"]}
