"""Star-schema CSV exports for the Power BI companion report.

Reuses the already-computed pipeline outputs (cycles_full.csv,
decline_fits_full.csv, decline_economics_full.csv, well_profiles.csv) rather than recomputing
anything, same convention as economics.py and app.py: this module only
reshapes what notebooks/detect_cycles_full.py, fit_declines_full.py, and
economics_full.py already produced.

Run with: python -m petro_decline.bi_export
(requires the full pipeline above to have already run)

Outputs to bi_exports/:
  dim_battery.csv  one row per battery
  dim_well.csv     one row per well that went through cycle detection
  fact_cycle.csv   one row per fittable cycle, the table Power BI measures
                   are built against (now with steam, SOR, IRR and payback)
  fact_well_month.csv  one row per well per month: oil, hours on production,
                   uptime and steam injected, for production-history visuals
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
NOTEBOOK_OUTPUT_DIR = _PROJECT_ROOT / "notebooks" / "output"
BI_EXPORT_DIR = _PROJECT_ROOT / "bi_exports"

# Not tracked anywhere else in the codebase (TARGET_BATTERIES only maps a
# facility ID to a battery name) — both batteries are Imperial Oil, per the
# README's battery table.
BATTERY_OPERATORS = {
    "Mahihkan Battery 02-21": "Imperial Oil",
    "Nabiye 11-23": "Imperial Oil",
}


def build_dim_well(cycles: pd.DataFrame, fits: pd.DataFrame, profiles: pd.DataFrame) -> pd.DataFrame:
    """One row per well that went through cycle detection, the same well
    universe as the dashboard's "wells analyzed" count (every well in
    cycles_full.csv, not just wells with a fittable or high-confidence
    cycle). A well with zero fittable cycles (e.g. startup-ramp-only) gets
    0 for both cycle counts rather than being dropped. NewInWindow and
    IsRedrill come from the well profile.
    """
    well_universe = cycles[["Battery", "FromToID"]].drop_duplicates()

    per_well = (
        fits.groupby(["Battery", "FromToID"])
        .agg(
            TotalCycles=("cycle_number", "count"),
            TotalHighConfidenceCycles=("low_confidence", lambda flags: int((~flags).sum())),
        )
        .reset_index()
    )

    flags = profiles[["Battery", "FromToID", "new_in_window", "is_redrill"]].rename(
        columns={"new_in_window": "NewInWindow", "is_redrill": "IsRedrill"}
    )
    dim_well = well_universe.merge(per_well, on=["Battery", "FromToID"], how="left").merge(
        flags, on=["Battery", "FromToID"], how="left"
    )
    dim_well["TotalCycles"] = dim_well["TotalCycles"].fillna(0).astype(int)
    dim_well["TotalHighConfidenceCycles"] = dim_well["TotalHighConfidenceCycles"].fillna(0).astype(int)

    return (
        dim_well.rename(columns={"FromToID": "WellID"})
        .sort_values(["Battery", "WellID"])
        .reset_index(drop=True)[
            ["WellID", "Battery", "TotalCycles", "TotalHighConfidenceCycles", "NewInWindow", "IsRedrill"]
        ]
    )


def build_dim_battery(dim_well: pd.DataFrame) -> pd.DataFrame:
    """One row per battery. Both cycle averages are kept, and labeled
    differently, since "avg cycles per well" is ambiguous on its own —
    the dashboard's own headline number is the high-confidence average.
    """
    rows = []
    for battery, group in dim_well.groupby("Battery"):
        rows.append(
            {
                "Battery": battery,
                "Operator": BATTERY_OPERATORS.get(battery, "Unknown"),
                "TotalWells": len(group),
                "AvgCyclesPerWell": round(group["TotalCycles"].mean(), 2),
                "AvgHighConfidenceCyclesPerWell": round(group["TotalHighConfidenceCycles"].mean(), 2),
            }
        )
    return pd.DataFrame(rows).sort_values("Battery").reset_index(drop=True)


def build_fact_cycle(fits: pd.DataFrame, econ: pd.DataFrame, steam: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per fittable cycle (startup ramps already excluded in
    decline_fits_full.csv). EUR/NPV come from decline_economics_full.csv,
    which only has rows for high-confidence cycles — a low-confidence
    cycle gets a blank EUR/NPV here, exactly like the dashboard never
    prices one.
    """
    econ_cols = [c for c in ["Battery", "FromToID", "cycle_number", "EUR", "NPV", "IRR", "payback_months", "steam_cost"] if c in econ]
    merged = fits.merge(econ[econ_cols], on=["Battery", "FromToID", "cycle_number"], how="left")
    steam_cols = ["cycle_basis", "steam_m3", "steam_source", "cycle_oil_m3", "cycle_sor", "steam_lead_months"]
    if steam is not None:
        merged = merged.merge(
            steam[["Battery", "FromToID", "cycle_start", *steam_cols]].astype({"cycle_start": str}),
            on=["Battery", "FromToID", "cycle_start"],
            how="left",
        )
    for col in [*steam_cols, "IRR", "payback_months", "steam_cost"]:
        if col not in merged:
            merged[col] = pd.NA

    fact_cycle = pd.DataFrame(
        {
            "WellID": merged["FromToID"],
            "Battery": merged["Battery"],
            "CycleNumber": merged["cycle_number"],
            "CycleStart": merged["cycle_start"],
            "DurationMonths": merged["duration_months"],
            "Model": merged["model"],
            "Qi": merged["qi"],
            "Di": merged["Di"],
            "B": merged["b"],
            "RSquared": merged["r_squared"],
            "IsHighConfidence": ~merged["low_confidence"],
            "LowConfidenceReason": merged["low_confidence_reason"],
            "EUR": merged["EUR"],
            "NPV": merged["NPV"],
            "IRR": merged["IRR"],
            "PaybackMonths": merged["payback_months"],
            "CycleBasis": merged["cycle_basis"],
            "SteamM3": merged["steam_m3"],
            "SteamSource": merged["steam_source"],
            "SteamLeadMonths": merged["steam_lead_months"],
            "SteamCost": merged["steam_cost"],
            "CycleOilM3": merged["cycle_oil_m3"],
            "CycleSOR": merged["cycle_sor"],
        }
    )
    return fact_cycle.sort_values(["Battery", "WellID", "CycleNumber"]).reset_index(drop=True)


def build_fact_well_month(well_level: pd.DataFrame, steam: pd.DataFrame, battery: str, wells: set[str]) -> pd.DataFrame:
    """Monthly oil, hours on production, uptime and steam for each analyzed well in one battery."""
    from petro_decline.data import OIL_LIKE_PRODUCTS

    oil = well_level[well_level["ProductID"].isin(OIL_LIKE_PRODUCTS) & well_level["FromToID"].isin(wells)]
    monthly = oil.groupby(["FromToID", "ProductionMonth"]).agg(OilM3=("Volume", "sum"), HoursOn=("Hours", "max")).reset_index()
    steam_monthly = steam[steam["FromToID"].isin(wells)].groupby(["FromToID", "ProductionMonth"])["SteamVolume"].sum().rename("SteamM3").reset_index()
    out = monthly.merge(steam_monthly, on=["FromToID", "ProductionMonth"], how="outer")
    out[["OilM3", "HoursOn", "SteamM3"]] = out[["OilM3", "HoursOn", "SteamM3"]].fillna(0.0)
    month = pd.to_datetime(out["ProductionMonth"])
    out["Uptime"] = (out["HoursOn"] / (month.dt.days_in_month * 24)).clip(upper=1.0)
    out.insert(0, "Battery", battery)
    return out.rename(columns={"FromToID": "WellID", "ProductionMonth": "Month"}).sort_values(["WellID", "Month"]).reset_index(drop=True)


def main() -> None:
    BI_EXPORT_DIR.mkdir(exist_ok=True)

    cycles = pd.read_csv(NOTEBOOK_OUTPUT_DIR / "cycles_full.csv")
    fits = pd.read_csv(NOTEBOOK_OUTPUT_DIR / "decline_fits_full.csv")
    econ = pd.read_csv(NOTEBOOK_OUTPUT_DIR / "decline_economics_full.csv")
    profiles = pd.read_csv(NOTEBOOK_OUTPUT_DIR / "well_profiles.csv")

    dim_well = build_dim_well(cycles, fits, profiles)
    dim_battery = build_dim_battery(dim_well)
    steam_path = NOTEBOOK_OUTPUT_DIR / "cycle_steam_full.csv"
    steam = pd.read_csv(steam_path) if steam_path.exists() else None
    fact_cycle = build_fact_cycle(fits, econ, steam)

    from petro_decline.data import TARGET_BATTERIES
    from petro_decline.steam import load_battery_steam

    processed = _PROJECT_ROOT / "data" / "processed"
    month_frames = []
    for name in TARGET_BATTERIES.values():
        well_level = pd.read_csv(processed / f"{name.lower().replace(' ', '_')}_well_level.csv")
        battery_steam = load_battery_steam(name, processed).astype({"ProductionMonth": str})
        battery_steam["ProductionMonth"] = battery_steam["ProductionMonth"].str[:7]
        wells = set(dim_well.loc[dim_well["Battery"] == name, "WellID"])
        month_frames.append(build_fact_well_month(well_level, battery_steam, name, wells))
    fact_well_month = pd.concat(month_frames, ignore_index=True)
    steamed = set(fact_well_month.loc[fact_well_month["SteamM3"] > 0, "WellID"])
    dim_well["SteamedInWindow"] = dim_well["WellID"].isin(steamed)

    dim_battery.to_csv(BI_EXPORT_DIR / "dim_battery.csv", index=False)
    dim_well.to_csv(BI_EXPORT_DIR / "dim_well.csv", index=False)
    fact_cycle.to_csv(BI_EXPORT_DIR / "fact_cycle.csv", index=False)
    fact_well_month.to_csv(BI_EXPORT_DIR / "fact_well_month.csv", index=False)

    print(f"dim_battery.csv: {len(dim_battery)} rows -> {BI_EXPORT_DIR / 'dim_battery.csv'}")
    print(f"dim_well.csv: {len(dim_well)} rows -> {BI_EXPORT_DIR / 'dim_well.csv'}")
    print(f"fact_cycle.csv: {len(fact_cycle)} rows -> {BI_EXPORT_DIR / 'fact_cycle.csv'}")
    print(f"fact_well_month.csv: {len(fact_well_month)} rows -> {BI_EXPORT_DIR / 'fact_well_month.csv'}")


if __name__ == "__main__":
    main()
