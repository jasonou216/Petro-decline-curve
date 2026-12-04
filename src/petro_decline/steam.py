"""Steam per cycle: what each CSS cycle actually cost in steam, from public data.

Petrinex reports steam injection per well per month (cold-water-equivalent m3)
at the injection facility, not the battery. `data.py` keeps those rows and
matches them to the battery's wells by well ID.

Steam goes in as an *episode*: one or more consecutive months of injection
(at Mahihkan often five or six months), then a soak, then production peaks.
`steam_episodes` finds those episodes, and `cycles.detect_steam_cycles` turns
each one into a production cycle that carries the episode's steam volume.

For wells with no steam through their own wellbore (production driven by
neighbouring injectors), a cycle's steam is allocated from the Cold Lake
scheme's steam-oil ratio in the AER's ST53 report instead, and labelled so.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

MAX_EPISODE_GAP_MONTHS = 1

SOURCE_PETRINEX = "petrinex"  # the well's own steam episode
SOURCE_ST53 = "st53_sor_allocation"  # no steam through this well; scheme SOR x cycle oil

# Imperial's Cold Lake scheme (AER approval 8558) covers both batteries.
ST53_APPROVAL_PREFIX = "8558"
ST53_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def load_battery_steam(battery_name: str, processed_dir: Path) -> pd.DataFrame:
    """The battery's well-level steam rows written by data.py (empty if that file doesn't exist)."""
    path = processed_dir / f"{battery_name.lower().replace(' ', '_')}_steam.csv"
    if not path.exists():
        return pd.DataFrame(columns=["ProductionMonth", "FromToID", "SteamVolume", "SteamHours", "InjectionFacilityID"])
    return pd.read_csv(path, parse_dates=["ProductionMonth"])


def _month_index(month: pd.Timestamp) -> int:
    return month.year * 12 + month.month - 1


def well_steam_series(steam: pd.DataFrame, well_id: str, index: pd.DatetimeIndex) -> pd.Series:
    """Monthly steam injected into one well (CWE m3), zero where none was reported."""
    rows = steam[steam["FromToID"] == well_id]
    series = rows.groupby("ProductionMonth")["SteamVolume"].sum()
    return series.reindex(index, fill_value=0.0)


@dataclass(frozen=True)
class SteamEpisode:
    """Consecutive months of steam injection into one well."""

    start: pd.Timestamp
    end: pd.Timestamp
    volume: float
    schedule: list  # (months after start, m3) for each month with steam


def steam_episodes(steam: pd.Series, max_gap_months: int = MAX_EPISODE_GAP_MONTHS) -> list[SteamEpisode]:
    """Group a well's monthly steam into episodes.

    Months with steam separated by at most `max_gap_months` months without any
    belong to the same episode (injection is sometimes paused for a month).
    """
    months = steam[steam > 0]
    episodes: list[SteamEpisode] = []
    current: list[tuple[pd.Timestamp, float]] = []
    for month, volume in months.items():
        if current and _month_index(month) - _month_index(current[-1][0]) > max_gap_months + 1:
            episodes.append(_episode(current))
            current = []
        current.append((month, float(volume)))
    if current:
        episodes.append(_episode(current))
    return episodes


def _episode(months: list[tuple[pd.Timestamp, float]]) -> SteamEpisode:
    start = months[0][0]
    return SteamEpisode(
        start=start,
        end=months[-1][0],
        volume=sum(v for _, v in months),
        schedule=[(_month_index(m) - _month_index(start), v) for m, v in months],
    )


def format_schedule(schedule: list[tuple[int, float]]) -> str:
    """Compact text form for CSV: 'offset:m3;offset:m3'."""
    return ";".join(f"{offset}:{volume:.1f}" for offset, volume in schedule)


def parse_schedule(text: str | float | None) -> list[tuple[int, float]]:
    """Inverse of `format_schedule`; blank/NaN gives an empty schedule."""
    if not isinstance(text, str) or not text:
        return []
    return [(int(o), float(v)) for o, v in (part.split(":") for part in text.split(";"))]


def load_st53_sor(paths: list[Path], approval_prefix: str = ST53_APPROVAL_PREFIX) -> pd.DataFrame:
    """Monthly scheme bitumen, steam and steam-oil ratio from AER ST53 workbooks.

    Each workbook holds one year, with rates per calendar day by month. Later
    files win where years overlap (a "current" file restates the year so far).

    Returns:
        One row per month: Month, bitumen_m3_per_day, steam_m3_per_day, sor.
    """
    frames = {}
    for path in paths:
        book = pd.ExcelFile(path)
        year = int(str(book.parse("BITUMEN", header=None).iloc[0, 0]).split()[1])
        values = {}
        for sheet in ("BITUMEN", "STEAM"):
            table = book.parse(sheet, header=3)
            row = table[table["Approval Number"].astype(str).str.startswith(approval_prefix)]
            if row.empty:
                raise ValueError(f"{path.name}: no scheme with approval {approval_prefix} on sheet {sheet}")
            values[sheet] = pd.to_numeric(row.iloc[0][ST53_MONTHS], errors="coerce").to_numpy()
        months = pd.date_range(f"{year}-01-01", periods=12, freq="MS")
        frames[year] = pd.DataFrame(
            {"Month": months, "bitumen_m3_per_day": values["BITUMEN"], "steam_m3_per_day": values["STEAM"]}
        ).dropna()
    st53 = pd.concat([frames[y] for y in sorted(frames)], ignore_index=True)
    st53["sor"] = st53["steam_m3_per_day"] / st53["bitumen_m3_per_day"]
    return st53


def st53_sor_for_month(st53: pd.DataFrame, month: pd.Timestamp) -> float:
    """Scheme SOR for the trailing 12 months up to `month` (nearest data if outside the report's range)."""
    window = st53[(st53["Month"] <= month) & (st53["Month"] > month - pd.DateOffset(months=12))]
    if window.empty:
        window = st53.iloc[(st53["Month"] - month).abs().argsort()[:12]]
    return float(window["steam_m3_per_day"].sum() / window["bitumen_m3_per_day"].sum())
