"""
Sectors — the hand-made SECTOR_MAP first, then the GICS sector from the
S&P 500 list (Wikipedia), in SECTOR_MAP's words.
"""

from config import SECTOR_MAP
from form4_fetcher import get_sp500_sectors

GICS_NAMES = {"Information Technology": "Technology", "Health Care": "Healthcare"}


def sector_of(symbol: str) -> str:
    """The symbol's sector, or "Unknown" if neither source has it."""
    if symbol in SECTOR_MAP:
        return SECTOR_MAP[symbol]
    gics = get_sp500_sectors().get(symbol)
    if not gics:
        return "Unknown"
    sector, sub_industry = gics
    if "Semiconductor" in sub_industry:
        return "Semiconductors"
    return GICS_NAMES.get(sector, sector)
