"""Hard rule: paper only. The robot refuses to start against any other Alpaca address."""

import pathlib
import subprocess
import sys

import pytest

import config

REPO = pathlib.Path(__file__).resolve().parent.parent
PAPER = "https://paper-api.alpaca.markets"


def test_the_robot_trades_on_paper():
    assert config.ALPACA_BASE_URL == PAPER


@pytest.mark.parametrize("url", [
    "https://api.alpaca.markets",                       # live trading
    "https://paper-api.alpaca.markets.example.com",     # look-alike
    "http://paper-api.alpaca.markets",                  # not https
    "",
])
def test_any_other_address_is_refused(url):
    with pytest.raises(RuntimeError, match="Paper trading only"):
        config.require_paper(url)


def test_the_paper_address_is_accepted():
    config.require_paper(PAPER)


@pytest.mark.parametrize("flags", [[], ["-O"]], ids=["normal", "optimized"])
def test_editing_the_address_stops_the_robot_at_startup(tmp_path, flags):
    """-O strips assert statements, so the check must not be one."""
    source = (REPO / "config.py").read_text()
    assert f'ALPACA_BASE_URL = "{PAPER}"' in source
    (tmp_path / "config.py").write_text(
        source.replace(f'ALPACA_BASE_URL = "{PAPER}"', 'ALPACA_BASE_URL = "https://api.alpaca.markets"'))
    run = subprocess.run([sys.executable, *flags, "-c", "import config"],
                         cwd=tmp_path, capture_output=True, text=True)
    assert run.returncode != 0
    assert "Paper trading only" in run.stderr


def test_no_file_holds_the_live_trading_address():
    live = "https://api.alpaca.markets"
    offenders = [p.name for p in REPO.glob("*.py") if live in p.read_text()]
    offenders += [p.name for p in (REPO / "advisors").glob("*.py") if live in p.read_text()]
    assert offenders == []
