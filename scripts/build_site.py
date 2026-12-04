"""Export the pipeline outputs to JSON for the static website in site/.

The website does no fitting. It reads what the pipeline already produced
(notebooks/output/ and data/processed/) and redoes only the cheap parts in
the browser: drawing fitted curves and repricing a well's cycles when the
sliders move. This script is the only bridge between the two, so the site
never needs Python, a server, or a wake-up.

Run with: python scripts/build_site.py
Writes:    site/data/meta.json, site/data/wells_<battery>.json
"""

from __future__ import annotations

import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from petro_decline import economics  # noqa: E402
from petro_decline.data import OIL_LIKE_PRODUCTS, TARGET_BATTERIES, well_hours_series, well_oil_series  # noqa: E402
from petro_decline.downtime import uptime_fraction  # noqa: E402
from petro_decline.steam import SOURCE_PETRINEX, load_battery_steam, parse_schedule, well_steam_series  # noqa: E402

OUTPUT_DIR = ROOT / "notebooks" / "output"
PROCESSED_DIR = ROOT / "data" / "processed"
SITE_DATA = ROOT / "site" / "data"


def slug(name: str) -> str:
    return name.lower().replace(" ", "_")


def clean(value):
    """JSON-safe scalar: NaN/inf become None, numpy types become Python types, floats are rounded."""
    if value is None:
        return None
    if isinstance(value, bool) or (hasattr(value, "dtype") and value.dtype == bool):
        return bool(value)
    if isinstance(value, int):
        return int(value)
    try:
        f = float(value)
    except (TypeError, ValueError):
        return value
    if math.isnan(f) or math.isinf(f):
        return None
    if f.is_integer() and abs(f) < 1e15:
        return int(f)
    return float(f"{f:.8g}")


def run_assumptions() -> dict:
    """The assumptions the stored NPVs were computed with (economics_run.json)."""
    return json.loads((OUTPUT_DIR / "economics_run.json").read_text(encoding="utf-8"))


def latest_price(fallback: dict) -> dict:
    """Today's WTI (with the last 20 daily prices) from EIA if EIA_API_KEY is set, else the run's price."""
    if not os.environ.get("EIA_API_KEY"):
        return {**fallback, "source": "economics run (no EIA key at build time)"}
    try:
        history = economics.fetch_wti_history(days=20)
    except Exception as exc:  # noqa: BLE001 - any failure falls back, the site must still build
        print(f"WARNING: EIA fetch failed ({exc}), using the run's price")
        return {**fallback, "source": "economics run (EIA fetch failed at build time)"}
    as_of, value = history[-1]
    # history feeds the home page ticker (daily change); oldest first
    return {"value": value, "as_of": as_of, "source": "EIA, fetched at build time", "history": [[d, v] for d, v in history]}


def battery_stats(well_list: pd.DataFrame, econ: pd.DataFrame, steam_cycles: pd.DataFrame) -> dict:
    """Overview-card aggregates for one battery."""
    with_cycles = well_list[well_list["n_cycles"] > 0]
    anchored = steam_cycles[(steam_cycles["steam_source"] == SOURCE_PETRINEX) & ~steam_cycles["is_startup_ramp"]]
    return {
        "wells": len(well_list),
        "steamed_wells": int(well_list["steamed"].sum()),
        "hc_cycles": int(well_list["n_cycles"].sum()),
        "avg_hc_cycles": well_list["n_cycles"].sum() / len(well_list) if len(well_list) else 0,
        "eur_m3": well_list["total_EUR"].sum(),
        "npv": with_cycles["total_NPV"].sum(),
        "cycles_negative_pct": 100 * (econ["NPV"] < 0).mean() if len(econ) else 0,
        "steam_anchored_cycles": len(anchored),
        "median_cycle_sor": anchored["cycle_sor"].median() if len(anchored) else None,
        "median_steam_per_cycle_m3": anchored["steam_m3"].median() if len(anchored) else None,
    }


def first_to_second(econ: pd.DataFrame) -> dict:
    """Share of wells whose qi and EUR fall from their 1st to 2nd high-confidence cycle."""
    first = econ[econ["hc_sequence"] == 1].set_index(["Battery", "FromToID"])
    second = econ[econ["hc_sequence"] == 2].set_index(["Battery", "FromToID"])
    paired = first.join(second, lsuffix="_1", rsuffix="_2", how="inner")
    if paired.empty:
        return {"wells": 0, "qi_down_pct": None, "eur_down_pct": None}
    return {
        "wells": len(paired),
        "qi_down_pct": 100 * (paired["qi_2"] < paired["qi_1"]).mean(),
        "eur_down_pct": 100 * (paired["EUR_2"] < paired["EUR_1"]).mean(),
    }


def battery_monthly(well_level: pd.DataFrame, steam: pd.DataFrame, wells: set[str], st53: pd.DataFrame) -> list[dict]:
    """Battery totals per month for the analyzed wells: oil, steam, producing wells, steam/oil, scheme SOR."""
    oil = well_level[well_level["ProductID"].isin(OIL_LIKE_PRODUCTS) & well_level["FromToID"].isin(wells)]
    by_month = oil.groupby("ProductionMonth").agg(oil=("Volume", "sum"), producing=("Volume", lambda v: int((v > 0).sum())))
    injected = steam[steam["FromToID"].isin(wells)].groupby("ProductionMonth")["SteamVolume"].sum()
    by_month["steam"] = injected.reindex(by_month.index, fill_value=0.0)
    scheme = st53.set_index("Month")["sor"]
    rows = []
    for month, r in by_month.iterrows():
        rows.append(
            {
                "m": month.strftime("%Y-%m"),
                "oil": round(float(r["oil"])),
                "steam": round(float(r["steam"])),
                "wells": int(r["producing"]),
                "schemeSor": clean(round(float(scheme[month]), 3)) if month in scheme.index else None,
            }
        )
    return rows


def main() -> None:
    SITE_DATA.mkdir(parents=True, exist_ok=True)

    cycles = pd.read_csv(OUTPUT_DIR / "cycles_full.csv", parse_dates=["start", "end"])
    fits = pd.read_csv(OUTPUT_DIR / "decline_fits_full.csv", parse_dates=["cycle_start"])
    econ = pd.read_csv(OUTPUT_DIR / "decline_economics_full.csv", parse_dates=["cycle_start"])
    summary = pd.read_csv(OUTPUT_DIR / "well_economics_summary.csv")
    profiles = pd.read_csv(OUTPUT_DIR / "well_profiles.csv")
    outages = pd.read_csv(OUTPUT_DIR / "outage_months.csv", parse_dates=["Month"])
    downtime = pd.read_csv(OUTPUT_DIR / "downtime_months.csv", parse_dates=["Month"])
    steam_cycles = pd.read_csv(OUTPUT_DIR / "cycle_steam_full.csv", parse_dates=["cycle_start"])
    st53 = pd.read_csv(OUTPUT_DIR / "st53_scheme_monthly.csv", parse_dates=["Month"])

    well_list = cycles.groupby(["Battery", "FromToID"], as_index=False)["cycle_basis"].first()
    well_list = well_list.merge(summary, on=["Battery", "FromToID"], how="left")
    well_list["steamed"] = well_list["cycle_basis"] == "steam"
    well_list["n_cycles"] = well_list["n_cycles"].fillna(0).astype(int)
    well_list[["total_EUR", "total_NPV"]] = well_list[["total_EUR", "total_NPV"]].fillna(0.0)

    run = run_assumptions()
    a = run["assumptions"]
    headline = {"value": a["wti_price"]["value"], "as_of": a["wti_price"]["last_updated"], "source": a["wti_price"]["source"]}

    batteries_meta = []
    data_end = None
    for facility_id, name in TARGET_BATTERIES.items():
        well_level = pd.read_csv(PROCESSED_DIR / f"{slug(name)}_well_level.csv", parse_dates=["ProductionMonth"])
        steam = load_battery_steam(name, PROCESSED_DIR)
        end = well_level["ProductionMonth"].max()
        data_end = end if data_end is None else max(data_end, end)

        b_wells = well_list[well_list["Battery"] == name]
        b_econ = econ[econ["Battery"] == name]
        b_steam_cycles = steam_cycles[steam_cycles["Battery"] == name]
        b_profiles = profiles[profiles["Battery"] == name].set_index("FromToID")
        b_downtime = downtime[downtime["Battery"] == name].groupby("FromToID")["Month"].apply(list).to_dict()
        steam_by_cycle = b_steam_cycles.set_index(["FromToID", "cycle_start"])

        wells_out = []
        for well in b_wells.itertuples(index=False):
            oil = well_oil_series(well_level, well.FromToID)
            uptime = uptime_fraction(well_hours_series(well_level, well.FromToID, oil.index))
            well_steam = well_steam_series(steam, well.FromToID, oil.index)
            w_fits = fits[(fits["Battery"] == name) & (fits["FromToID"] == well.FromToID)].sort_values("cycle_start")
            w_econ = b_econ[b_econ["FromToID"] == well.FromToID].set_index("cycle_number")
            profile = b_profiles.loc[well.FromToID] if well.FromToID in b_profiles.index else None

            fit_rows = []
            for fit in w_fits.itertuples(index=False):
                row = {
                    "n": int(fit.cycle_number),
                    "start": fit.cycle_start.strftime("%Y-%m"),
                    "months": int(fit.duration_months),
                    "model": fit.model if isinstance(fit.model, str) else None,
                    "qi": clean(fit.qi),
                    "di": clean(fit.Di),
                    "b": clean(fit.b),
                    "r2": clean(fit.r_squared),
                    "low": bool(fit.low_confidence),
                    "why": fit.low_confidence_reason if isinstance(fit.low_confidence_reason, str) else "",
                }
                key = (well.FromToID, fit.cycle_start)
                if key in steam_by_cycle.index:
                    s = steam_by_cycle.loc[key]
                    row.update(
                        {
                            "steam": clean(round(float(s["steam_m3"]))),
                            "src": "own" if s["steam_source"] == SOURCE_PETRINEX else "st53",
                            "lead": int(s["steam_lead_months"]),
                            "sched": [[o, round(v, 1)] for o, v in parse_schedule(s["steam_schedule"])],
                            "cycOil": clean(round(float(s["cycle_oil_m3"]), 1)),
                            "sor": clean(round(float(s["cycle_sor"]), 3)) if pd.notna(s["cycle_sor"]) else None,
                        }
                    )
                if fit.cycle_number in w_econ.index:
                    e = w_econ.loc[fit.cycle_number]
                    row.update(
                        {
                            "hc": int(e["hc_sequence"]),
                            "eur": clean(e["EUR"]),
                            "npv": clean(e["NPV"]),
                            "irr": clean(e["IRR"]),
                            "payback": clean(e["payback_months"]),
                        }
                    )
                fit_rows.append(row)

            wells_out.append(
                {
                    "id": well.FromToID,
                    "start": oil.index[0].strftime("%Y-%m"),
                    "oil": [round(float(v), 1) for v in oil.to_numpy()],
                    "up": [None if pd.isna(v) else round(float(v), 2) for v in uptime.to_numpy()],
                    "steamM": [round(float(v)) for v in well_steam.to_numpy()],
                    "down": [m.strftime("%Y-%m") for m in b_downtime.get(well.FromToID, [])],
                    "basis": well.cycle_basis,
                    "fits": fit_rows,
                    "hcCycles": int(well.n_cycles),
                    "eur": clean(well.total_EUR),
                    "npv": clean(well.total_NPV),
                    "steamTotal": round(float(well_steam.sum())),
                    "newInWindow": bool(profile["new_in_window"]) if profile is not None else False,
                    "redrill": bool(profile["is_redrill"]) if profile is not None else False,
                }
            )

        grouped = b_econ.groupby("hc_sequence")
        medians = grouped[["qi", "EUR", "NPV"]].median()
        medians["wells"] = grouped.size()
        anchored = b_steam_cycles[(b_steam_cycles["steam_source"] == SOURCE_PETRINEX) & ~b_steam_cycles["is_startup_ramp"]]
        medians = medians.reset_index()
        excluded = b_profiles["excluded_reason"].fillna("").value_counts().to_dict()
        excluded.pop("", None)

        file_name = f"wells_{slug(name)}.json"
        (SITE_DATA / file_name).write_text(
            json.dumps(
                {
                    "battery": name,
                    "wells": wells_out,
                    "medians": [{k: clean(v) for k, v in r.items()} for r in medians.to_dict("records")],
                    "outages": [m.strftime("%Y-%m") for m in outages.loc[outages["Battery"] == name, "Month"]],
                    "monthly": battery_monthly(well_level, steam, set(b_wells["FromToID"]), st53),
                    "steamCycles": len(anchored),
                },
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )
        steamed_econ = b_econ[b_econ["steam_source"] == SOURCE_PETRINEX]
        batteries_meta.append(
            {
                "name": name,
                "facility_id": facility_id,
                "file": file_name,
                "data_start": well_level["ProductionMonth"].min().strftime("%Y-%m"),
                "stats": {k: clean(v) for k, v in battery_stats(b_wells, b_econ, b_steam_cycles).items()},
                "first_to_second": {k: clean(v) for k, v in first_to_second(b_econ).items()},
                "first_to_second_steam": {k: clean(v) for k, v in first_to_second(steamed_econ).items()},
                "excluded": {k: int(v) for k, v in excluded.items()},
            }
        )
        print(f"{name}: {len(wells_out)} wells -> site/data/{file_name}")

    def value(key: str) -> float:
        return a[key]["value"]

    fitted = fits.merge(steam_cycles[["Battery", "FromToID", "cycle_start", "cycle_basis"]], on=["Battery", "FromToID", "cycle_start"], how="left")
    meta = {
        "built": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "data_end": data_end.strftime("%Y-%m"),
        "headline_wti": headline,
        "latest_wti": latest_price(headline),
        "economics_run_at": run["run_at"],
        "st53_through": st53["Month"].max().strftime("%Y-%m"),
        "assumptions": {
            k: a[k]
            for k in (
                "wcs_differential",
                "discount_rate",
                "opex_per_bbl",
                "gas_price_usd_per_gj",
                "steam_fuel_gj_per_m3",
                "steam_other_cost_per_m3",
                "steam_lead_months",
            )
        },
        "steam_cost_per_m3": run["derived"]["steam_cost_usd_per_m3"],
        "bbl_per_m3": economics.BBL_PER_M3,
        "batteries": batteries_meta,
        "first_to_second_all": {k: clean(v) for k, v in first_to_second(econ).items()},
        "first_to_second_steam": {k: clean(v) for k, v in first_to_second(econ[econ["steam_source"] == SOURCE_PETRINEX]).items()},
        "totals": {
            "wells": len(well_list),
            "steamed_wells": int(well_list["steamed"].sum()),
            "hc_cycles": len(econ),
            "npv": clean(econ["NPV"].sum()),
            "cycles_negative_pct": clean(100 * (econ["NPV"] < 0).mean()),
            "fitted_cycles": len(fits),
            "steam_anchored_fitted": int((fitted["cycle_basis"] == "steam").sum()),
            "low_confidence_pct": clean(100 * fits["low_confidence"].mean()),
            "downtime_months": len(downtime),
        },
    }
    (SITE_DATA / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"meta.json written (run WTI ${headline['value']}, latest ${meta['latest_wti']['value']})")


if __name__ == "__main__":
    main()
