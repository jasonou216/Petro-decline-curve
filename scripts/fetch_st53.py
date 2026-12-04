"""Download the AER ST53 (Alberta In Situ Oil Sands Production Summary) workbooks.

The current-year file is replaced every month; the year-end files for earlier
years never change, so they are only downloaded if missing.

Run with: python scripts/fetch_st53.py
Writes:   data/raw/st53/ST53_*.xls
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "raw" / "st53"

CURRENT = "https://www.aer.ca/documents/sts/ST53/ST53_Current.xls"
FIRST_YEAR = 2022  # Petrinex well data starts here, so earlier ST53 years aren't needed
# The AER has used a few file names and folders for year-end editions over time.
YEAR_END_PATTERNS = [
    "https://www.aer.ca/prd/documents/sts/ST53/ST53_{year}-12.xls",
    "https://www.aer.ca/prd/documents/sts/ST53/ST53_{year}.xls",
    "https://www.aer.ca/documents/sts/ST53/ST53_{year}-12.xls",
    "https://www.aer.ca/documents/sts/ST53/ST53_{year}.xls",
]
HEADERS = {"User-Agent": "Mozilla/5.0 (petro-decline-curve data refresh)"}


def download(url: str, path: Path) -> None:
    response = requests.get(url, headers=HEADERS, timeout=60)
    response.raise_for_status()
    if not response.content.startswith(b"\xd0\xcf\x11\xe0"):  # OLE2 header of a real .xls
        raise ValueError(f"{url} didn't return an .xls file")
    path.write_bytes(response.content)
    print(f"{path.name}: {len(response.content) / 1e3:.0f} KB")


def fetch_year_end(year: int) -> None:
    """Download one year-end edition if no file for that year exists yet; quiet if not published."""
    if any(OUT.glob(f"ST53_{year}*.xls")):
        return
    for pattern in YEAR_END_PATTERNS:
        url = pattern.format(year=year)
        try:
            download(url, OUT / url.rsplit("/", 1)[1])
            return
        except (requests.RequestException, ValueError):
            continue
    print(f"ST53 {year}: no year-end edition found (the current-year file covers it until one is posted)")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for year in range(FIRST_YEAR, date.today().year):
        fetch_year_end(year)
    download(CURRENT, OUT / "ST53_Current.xls")


if __name__ == "__main__":
    main()
