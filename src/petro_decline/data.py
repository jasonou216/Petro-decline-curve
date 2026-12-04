"""Pull and clean Alberta well production data from Petrinex.

Petrinex publishes one province-wide "Conventional Volumetric Data" file per month
at ``PETRINEX_URL_TEMPLATE``. Each file is a full AB dump (~500k rows, ~120MB
uncompressed) double-zipped by the API (an outer .zip containing an inner .zip
containing the actual .CSV) — we only need a few thousand rows out of it (our two
target batteries), so `load_and_filter_month` unzips and filters entirely in memory
and never writes the province-wide file to disk at all. Only the small,
already-filtered per-month result is written, to `data/processed/monthly/` — that
also serves as the resume checkpoint for `pull_range`.

Two things are kept from each month:

* Well production rows for the target batteries, with Petrinex's ``Hours``
  field (hours on production that month, reported on the OIL row). Hours is
  what separates a well that was down for half the month from one that is
  actually declining.
* Every well-level steam injection row in the province (``ActivityID == 'INJ'``,
  ``ProductID == 'STEAM'``, cold-water-equivalent m3). CSS wells inject through
  the same wellbore they produce from, but the steam is reported by a separate
  injection facility (e.g. "MAHIHKAN INJECTION SYSTEM"), so the rows are matched
  to the batteries by well ID after the pull rather than by facility.

Records must be filtered to `ActivityID == 'PROD'` (excludes SHUTIN/INVCL/INVOP/
REC/DISP/FLARE/FUEL/DIFF — those are status, accounting, or facility-transfer
records, not wellbore production) and `FromToIDType == 'WI'` (individual wellbore
records, as opposed to facility-to-facility transfers). Cold Lake is a CSS thermal
asset, so injector wells appear in the well-level data alongside producers and must
be identified and excluded before aggregating (see `identify_injectors`) — a CSS
pad's producing total would be corrupted by injector volumes.
"""

from __future__ import annotations

import io
import logging
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import requests

logger = logging.getLogger(__name__)

PETRINEX_URL_TEMPLATE = "https://www.petrinex.gov.ab.ca/publicdata/API/Files/AB/Vol/{year_month}/CSV"

PROCESSED_DIR = Path("data/processed")
MONTHLY_DIR = PROCESSED_DIR / "monthly"  # per-month filtered well-level checkpoints (enables resume)
CHECKPOINT_VERSION = "v2"  # v2 added Hours and the steam injection rows; older checkpoints are ignored
PRODUCTION_COLUMNS = ["ProductionMonth", "ReportingFacilityID", "FromToID", "ProductID", "Volume", "Hours"]
STEAM_COLUMNS = ["ProductionMonth", "ReportingFacilityID", "FromToID", "Volume", "Hours"]

# ReportingFacilityID -> human-readable name, confirmed against the June 2026 file.
TARGET_BATTERIES = {
    "ABBT0051212": "Mahihkan Battery 02-21",
    "ABBT0119087": "Nabiye 11-23",
}

PROD_ACTIVITY_ID = "PROD"
INJ_ACTIVITY_ID = "INJ"
STEAM_PRODUCT_ID = "STEAM"
WELL_FROM_TO_TYPE = "WI"

# Some operators report bitumen under ProductID 'OIL', others under 'BIT'.
OIL_LIKE_PRODUCTS = {"OIL", "BIT"}
INJECTOR_VOLUME_THRESHOLD = 1e-6  # m3, summed across all pulled history


def month_range(start: str, end: str) -> list[str]:
    """List 'YYYY-MM' strings from `start` to `end`, inclusive.

    Args:
        start: first month, as 'YYYY-MM'.
        end: last month, as 'YYYY-MM'.

    Returns:
        Ascending list of 'YYYY-MM' strings.
    """
    start_year, start_month = (int(part) for part in start.split("-"))
    end_year, end_month = (int(part) for part in end.split("-"))

    months = []
    year, month = start_year, start_month
    while (year, month) <= (end_year, end_month):
        months.append(f"{year:04d}-{month:02d}")
        month += 1
        if month > 12:
            month = 1
            year += 1
    return months


def monthly_checkpoint_path(year_month: str) -> Path:
    """Path to the small, filtered well-level CSV that checkpoints one month's pull."""
    return MONTHLY_DIR / f"{year_month}_filtered_{CHECKPOINT_VERSION}.csv"


def steam_checkpoint_path(year_month: str) -> Path:
    """Path to one month's province-wide well-level steam injection rows."""
    return MONTHLY_DIR / f"{year_month}_steam_{CHECKPOINT_VERSION}.csv"


def fetch_month_zip(year_month: str, timeout: int = 180) -> bytes | None:
    """Download one month's province-wide Petrinex Vol file (still double-zipped).

    Args:
        year_month: month to fetch, as 'YYYY-MM'.
        timeout: request timeout in seconds.

    Returns:
        Raw response bytes, or None if the month isn't available (network error or
        non-200 response) — logged and skipped rather than raising, so a multi-year
        pull doesn't die on one missing/unpublished month.
    """
    url = PETRINEX_URL_TEMPLATE.format(year_month=year_month)
    try:
        response = requests.get(url, timeout=timeout)
    except requests.RequestException as exc:
        logger.warning("%s: request failed (%s) — skipping", year_month, exc)
        return None
    if response.status_code != 200:
        logger.warning(
            "%s: HTTP %s — skipping (file may not be published yet)", year_month, response.status_code
        )
        return None
    return response.content


def extract_csv_bytes(outer_zip_bytes: bytes) -> bytes:
    """Unwrap the API's outer-zip-containing-inner-zip-containing-CSV, in memory.

    Args:
        outer_zip_bytes: raw bytes as returned by the Petrinex Files API.

    Returns:
        The raw CSV file bytes.
    """
    with zipfile.ZipFile(io.BytesIO(outer_zip_bytes)) as outer_zip:
        inner_zip_bytes = outer_zip.read(outer_zip.namelist()[0])
    with zipfile.ZipFile(io.BytesIO(inner_zip_bytes)) as inner_zip:
        return inner_zip.read(inner_zip.namelist()[0])


def filter_month(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split one raw province-wide month into (battery production rows, steam injection rows).

    Args:
        df: the month's CSV as read, all columns as strings.

    Returns:
        (well-level PROD rows for TARGET_BATTERIES with PRODUCTION_COLUMNS,
         well-level STEAM injection rows province-wide with STEAM_COLUMNS),
        Volume and Hours numeric.
    """
    df = df.copy()
    df["Volume"] = pd.to_numeric(df["Volume"], errors="coerce")
    df["Hours"] = pd.to_numeric(df["Hours"], errors="coerce")
    is_well = df["FromToIDType"] == WELL_FROM_TO_TYPE

    production = df[
        df["ReportingFacilityID"].isin(TARGET_BATTERIES) & (df["ActivityID"] == PROD_ACTIVITY_ID) & is_well
    ][PRODUCTION_COLUMNS]
    steam = df[(df["ActivityID"] == INJ_ACTIVITY_ID) & (df["ProductID"] == STEAM_PRODUCT_ID) & is_well][STEAM_COLUMNS]
    return production.copy(), steam.copy()


def load_and_filter_month(year_month: str) -> tuple[pd.DataFrame, pd.DataFrame, int] | None:
    """Download, unzip, and filter one month to well-level PROD rows for our batteries.

    Downloads straight into memory and filters before anything touches disk — a
    province-wide month is ~120MB uncompressed for ~500k rows, and we only keep a
    few thousand of them, so there's no reason to ever write the full file to
    `data/raw/`.

    Args:
        year_month: month to pull, as 'YYYY-MM'.

    Returns:
        (battery production rows, province-wide steam injection rows, compressed
        download size in bytes), or None if the month wasn't available.
    """
    outer_zip_bytes = fetch_month_zip(year_month)
    if outer_zip_bytes is None:
        return None

    csv_bytes = extract_csv_bytes(outer_zip_bytes)
    print(
        f"{year_month}: downloaded {len(outer_zip_bytes) / 1e6:.1f} MB compressed "
        f"-> {len(csv_bytes) / 1e6:.1f} MB CSV"
    )

    production, steam = filter_month(pd.read_csv(io.BytesIO(csv_bytes), dtype=str))
    return production, steam, len(outer_zip_bytes)


def identify_injectors(well_level: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split well-level production into (producers, injectors).

    A well is classified as an injector if its OIL/BIT volume summed across the
    *entire pulled history* is at or below `INJECTOR_VOLUME_THRESHOLD` — steam
    injectors report zero/near-zero oil or bitumen production even though they may
    report other activity. Injectors are returned separately rather than silently
    dropped, so they can be reviewed.

    Args:
        well_level: well-level production rows (all months, all target batteries),
            as returned by `load_and_filter_month`.

    Returns:
        (producers, injectors) — both well-level DataFrames, same columns as the
        input, partitioned by well.
    """
    # reindex against every well present in well_level: a well with no OIL/BIT rows
    # at all (never appears in oil_like) must still count as zero oil, not be
    # silently excluded from consideration.
    all_wells = well_level.set_index(["ReportingFacilityID", "FromToID"]).index.unique()
    oil_like = well_level[well_level["ProductID"].isin(OIL_LIKE_PRODUCTS)]
    oil_totals = oil_like.groupby(["ReportingFacilityID", "FromToID"])["Volume"].sum()
    oil_totals = oil_totals.reindex(all_wells, fill_value=0.0)
    injector_wells = oil_totals[oil_totals <= INJECTOR_VOLUME_THRESHOLD].index

    is_injector = well_level.set_index(["ReportingFacilityID", "FromToID"]).index.isin(injector_wells)
    injectors = well_level[is_injector]
    producers = well_level[~is_injector]
    return producers, injectors


def well_oil_series(well_level: pd.DataFrame, well_id: str) -> pd.Series:
    """Monthly oil-like (OIL + BIT) volume for one well, indexed by ProductionMonth.

    Sums OIL_LIKE_PRODUCTS rather than filtering to "OIL" alone, matching
    `identify_injectors`'s definition of production — a well reporting under
    "BIT" instead of "OIL" (neither battery in this dataset actually does,
    confirmed, but Cold Lake is a bitumen play, so it's not a hypothetical
    worth ignoring) used to pass the injector screen but then get an
    all-but-empty series here, a silent inconsistency rather than a real bug
    given today's data.

    Reindexed to a complete monthly range between the well's first and last
    reported month, with missing months filled as 0 — a month absent from
    Petrinex for this well means it wasn't producing (soak phase, shut-in),
    the same "absent means zero" treatment `identify_injectors` uses.

    Promoted here from notebooks/explore_cycle_detection.py once cycle
    detection was validated — this is the one place that shapes well-level
    rows into the per-well monthly series both cycle detection and Arps
    fitting (decline.py) build on.
    """
    well_df = well_level[(well_level["FromToID"] == well_id) & (well_level["ProductID"].isin(OIL_LIKE_PRODUCTS))]
    series = well_df.groupby("ProductionMonth")["Volume"].sum().sort_index()
    full_range = pd.date_range(series.index.min(), series.index.max(), freq="MS")
    return series.reindex(full_range, fill_value=0.0)


def aggregate_pad_production(well_level: pd.DataFrame) -> pd.DataFrame:
    """Sum monthly PROD volumes across producing wells, per battery per product.

    Args:
        well_level: well-level production rows for *producing* wells only (run
            `identify_injectors` first and pass in the producers half).

    Returns:
        One row per (ReportingFacilityID, ProductionMonth, ProductID) with summed
        Volume — the pad-level time series `decline.fit_decline` fits curves to.
        Batteries are kept separate (not combined) so they can be compared.
    """
    return (
        well_level.groupby(["ReportingFacilityID", "ProductionMonth", "ProductID"], as_index=False)["Volume"]
        .sum()
        .sort_values(["ReportingFacilityID", "ProductID", "ProductionMonth"])
        .reset_index(drop=True)
    )


def well_hours_series(well_level: pd.DataFrame, well_id: str, index: pd.DatetimeIndex) -> pd.Series:
    """Hours on production per month for one well, on the same monthly index as its oil series.

    Petrinex reports Hours on the OIL row. A month with no OIL row (shut in,
    soaking) has 0 hours, the same "absent means zero" rule as the oil series.
    """
    oil = well_level[(well_level["FromToID"] == well_id) & (well_level["ProductID"].isin(OIL_LIKE_PRODUCTS))]
    if "Hours" not in oil:
        return pd.Series(float("nan"), index=index)
    hours = oil.groupby("ProductionMonth")["Hours"].max()
    return hours.reindex(index, fill_value=0.0)


def steam_for_wells(steam: pd.DataFrame, well_ids: set[str]) -> pd.DataFrame:
    """Steam injection rows for a set of wells, summed per well per month (CWE m3, hours)."""
    rows = steam[steam["FromToID"].isin(well_ids)]
    return (
        rows.groupby(["ProductionMonth", "FromToID"], as_index=False)
        .agg(SteamVolume=("Volume", "sum"), SteamHours=("Hours", "max"), InjectionFacilityID=("ReportingFacilityID", "first"))
        .sort_values(["FromToID", "ProductionMonth"])
        .reset_index(drop=True)
    )


def pull_range(start: str, end: str, refresh_recent: int = 0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Pull, filter, and checkpoint every month in [start, end], resuming if interrupted.

    For each month: reuse its checkpoints if they exist in `MONTHLY_DIR` (resume
    support), otherwise download+filter it via `load_and_filter_month` and write
    them. Petrinex revises recent months as operators amend their filings, so
    the last `refresh_recent` months are always downloaded again.

    Args:
        start: first month, as 'YYYY-MM'.
        end: last month, as 'YYYY-MM'. Months Petrinex hasn't published yet are skipped.
        refresh_recent: re-download this many of the latest months even if checkpointed.

    Returns:
        (battery production rows, province-wide steam injection rows) for every
        successfully pulled month.
    """
    MONTHLY_DIR.mkdir(parents=True, exist_ok=True)

    months = month_range(start, end)
    refresh = set(months[-refresh_recent:]) if refresh_recent > 0 else set()
    total_download_mb = 0.0
    production_frames, steam_frames = [], []
    string_cols = {"ReportingFacilityID": str, "FromToID": str, "ProductID": str}

    for i, year_month in enumerate(months, start=1):
        checkpoint, steam_checkpoint = monthly_checkpoint_path(year_month), steam_checkpoint_path(year_month)

        if checkpoint.exists() and steam_checkpoint.exists() and year_month not in refresh:
            month_df = pd.read_csv(checkpoint, dtype=string_cols)
            steam_df = pd.read_csv(steam_checkpoint, dtype=string_cols)
            print(f"{year_month}: using existing checkpoint ({len(month_df)} rows)")
        else:
            result = load_and_filter_month(year_month)
            if result is None:
                continue
            month_df, steam_df, download_bytes = result
            if month_df.empty:
                print(f"{year_month}: published but no rows for the target batteries yet - skipping")
                continue
            total_download_mb += download_bytes / 1e6
            month_df.to_csv(checkpoint, index=False)
            steam_df.to_csv(steam_checkpoint, index=False)

        production_frames.append(month_df)
        steam_frames.append(steam_df)
        print(f"[{i}/{len(months)}] {year_month} done - cumulative download {total_download_mb:.1f} MB")

    if not production_frames:
        return pd.DataFrame(columns=PRODUCTION_COLUMNS), pd.DataFrame(columns=STEAM_COLUMNS)
    return pd.concat(production_frames, ignore_index=True), pd.concat(steam_frames, ignore_index=True)


if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO)

    parser = argparse.ArgumentParser(description="Pull Cold Lake battery production and steam injection from Petrinex.")
    parser.add_argument("--start", default="2022-01")  # earliest month the public Files API serves
    parser.add_argument("--end", default=date.today().strftime("%Y-%m"))
    parser.add_argument("--refresh-recent", type=int, default=0, help="re-download the latest N months (Petrinex amends them)")
    args = parser.parse_args()

    well_level_all, steam_all = pull_range(args.start, args.end, args.refresh_recent)
    producers, injectors = identify_injectors(well_level_all)

    # Tag every well (producer or injector) on the full well-level output, rather than
    # dropping injectors from it, so individual well behavior can be spot-checked either way.
    injector_keys = injectors[["ReportingFacilityID", "FromToID"]].drop_duplicates()
    injector_keys["IsInjector"] = True
    well_level_all = well_level_all.merge(injector_keys, on=["ReportingFacilityID", "FromToID"], how="left")
    well_level_all["IsInjector"] = well_level_all["IsInjector"].fillna(False).astype(bool)

    if injector_keys.empty:
        print("No injector wells flagged in this pull.")
    else:
        injector_keys.to_csv(PROCESSED_DIR / "injector_wells.csv", index=False)
        print(f"Flagged {len(injector_keys)} injector well(s) -> data/processed/injector_wells.csv")

    for facility_id, name in TARGET_BATTERIES.items():
        battery_wells = well_level_all[well_level_all["ReportingFacilityID"] == facility_id]
        if battery_wells.empty:
            print(f"{name} ({facility_id}): no rows pulled - skipping output")
            continue

        battery_producers = battery_wells[~battery_wells["IsInjector"]]
        pad_level = aggregate_pad_production(battery_producers)
        battery_steam = steam_for_wells(steam_all, set(battery_wells["FromToID"]))

        safe_name = name.lower().replace(" ", "_")
        battery_wells.to_csv(PROCESSED_DIR / f"{safe_name}_well_level.csv", index=False)
        pad_level.to_csv(PROCESSED_DIR / f"{safe_name}_pad_level.csv", index=False)
        battery_steam.to_csv(PROCESSED_DIR / f"{safe_name}_steam.csv", index=False)
        print(
            f"{name} ({facility_id}): {len(battery_wells)} well-level rows "
            f"({(battery_wells['IsInjector']).sum()} injector rows), {len(pad_level)} pad-level rows, "
            f"{len(battery_steam)} well-months of steam from {battery_steam['InjectionFacilityID'].nunique()} injection facilities"
        )
