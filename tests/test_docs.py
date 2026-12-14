"""Defect 11: the README and the monitoring doc describe the robot as it is."""

import re
from pathlib import Path

import pytest

import config

ROOT = Path(config.__file__).parent
README = (ROOT / "README.md").read_text()
MONITORING = (ROOT / "plan" / "monitoring.md").read_text()


def pct(x):
    return f"{x * 100:g}%"


@pytest.mark.parametrize("fact", [
    f"every {config.RUN_INTERVAL_MINUTES} minutes",
    f"DRY_RUN = {config.DRY_RUN}",
    config.ALPACA_BASE_URL,
    f"{pct(config.STARTER_PCT)} of equity",
    f"{pct(config.MAX_NAME_PCT)} per name",
    f"{pct(config.MAX_SECTOR_PCT)} per sector",
    f"{config.MAX_POSITIONS} positions",
    f"{pct(config.MIN_CASH_PCT)} cash",
    f"{config.STOP_ATR_MULT}× the {config.ATR_PERIOD}-day ATR",
    f"{pct(config.STOP_MIN_PCT)}–{pct(config.STOP_MAX_PCT)}",
    f"one third at +{pct(config.TRIM_GAINS[0])}",
    f"+{pct(config.TRIM_GAINS[1])}",
    f"{config.MIN_VOLUME:,} shares",
    f"{config.EARNINGS_BLACKOUT} sessions before earnings",
    f"{len(config.STOCK_UNIVERSE)} tickers",
    f"`{config.OPENAI_MODEL}`",
    f"`{config.SUMMARY_MODEL}`",
])
def test_readme_states_the_config(fact):
    assert fact in README


@pytest.mark.parametrize("stale", [
    "bracket", "take profit", "Risk per trade", "Hourly", "hourly", "5 GPT-4o advisors",
    "per day** (7 hourly runs)", "run_daily_summary(portfolio_snapshot)", "147.00, 157.50",
])
def test_readme_drops_what_is_no_longer_true(stale):
    assert stale not in README


def test_readme_lists_every_module_and_only_those():
    listed = set(re.findall(r"([\w/]+\.py)\b", README.split("## Project structure")[1].split("##")[0]))
    modules = {p.name for p in ROOT.glob("*.py")} | {f"advisors/{p.name}" for p in (ROOT / "advisors").glob("*.py") if p.name != "__init__.py"}
    listed = {("advisors/" + m if (ROOT / "advisors" / m).exists() and not (ROOT / m).exists() else m) for m in listed}
    assert listed == modules


def test_readme_warns_that_the_old_bot_ignores_dry_run():
    assert "alpaca_momentum_bot.py" in README and "ignores DRY_RUN" in README


@pytest.mark.parametrize("doc", ["README.md", "plan/monitoring.md",
                                 "docs/superpowers/plans/2026-05-12-performance-brief.md"])
def test_docs_have_no_personal_path(doc):
    text = (ROOT / doc).read_text()
    assert "/Users/" not in text and "GoogleDrive" not in text and "@gmail" not in text


def test_monitoring_doc_points_at_files_that_exist_now():
    assert "summaries/2026-04-12.md" not in MONITORING
    assert "Run hourly" not in MONITORING and "5 AI advisors" not in MONITORING
    for command in ["tail -f trading_bot.log", "DRY RUN", "pytest"]:
        assert command in MONITORING
