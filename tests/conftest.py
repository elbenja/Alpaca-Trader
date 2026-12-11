"""Shared fakes: no test reads the S&P 500 list from Wikipedia."""

import pytest


@pytest.fixture(autouse=True)
def no_sp500_list(monkeypatch):
    """Names outside SECTOR_MAP have no sector unless a test gives them one."""
    import sectors
    monkeypatch.setattr(sectors, "get_sp500_sectors", lambda: {})
