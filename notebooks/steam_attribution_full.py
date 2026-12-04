"""Steam per cycle for every detected cycle, plus a cross-check against AER ST53.

Steam-anchored cycles (cycle_basis == "steam", see cycles.detect_steam_cycles)
already carry their own episode's Petrinex steam. Peak-inferred cycles belong
to wells with no steam through their own wellbore; their production is driven
by neighbouring injectors, so they're allocated steam at the Cold Lake
scheme's steam-oil ratio from ST53 times the oil the cycle produced, and
labelled so. Either way the economics never fall back to a flat guess.

A cycle's SOR is its steam over the oil the well produced during the cycle.

The cross-check compares each battery's total steam/oil to the whole Imperial
Cold Lake scheme's SOR in ST53 (approval 8558). The batteries are part of the
scheme, so they should land in the same range but needn't match.

Run with: python notebooks/steam_attribution_full.py
(after detect_cycles_full.py; ST53 workbooks in data/raw/st53/, fetched by scripts/fetch_st53.py)

Outputs to notebooks/output/:
  - cycle_steam_full.csv   one row per detected cycle: steam_m3, schedule, lead, SOR, source
  - st53_scheme_monthly.csv  the ST53 scheme rows used
  - steam_report.txt       coverage and the ST53 cross-check
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from explore_cycle_detection import load_well_level  # noqa: E402
from petro_decline import economics  # noqa: E402
from petro_decline.data import OIL_LIKE_PRODUCTS, PROCESSED_DIR, TARGET_BATTERIES, well_oil_series  # noqa: E402
from petro_decline.steam import (  # noqa: E402
    SOURCE_PETRINEX,
    SOURCE_ST53,
    format_schedule,
    load_battery_steam,
    load_st53_sor,
    st53_sor_for_month,
)

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "notebooks" / "output"
ST53_DIR = ROOT / "data" / "raw" / "st53"


def st53_paths() -> list[Path]:
    """Year-end workbooks first, then the current one, so the current file wins for its year."""
    paths = sorted(p for p in ST53_DIR.glob("ST53_*.xls") if "Current" not in p.name)
    current = ST53_DIR / "ST53_Current.xls"
    return paths + ([current] if current.exists() else [])


def attribute_battery(name: str, cycles: pd.DataFrame, st53: pd.DataFrame, fallback_lead: int) -> pd.DataFrame:
    """Steam rows for every cycle in one battery."""
    well_level = load_well_level(name)
    rows = []
    for well_id, well_cycles in cycles[cycles["Battery"] == name].groupby("FromToID"):
        oil = well_oil_series(well_level, well_id)
        for cycle in well_cycles.itertuples(index=False):
            cycle_oil = float(oil[(oil.index >= cycle.start) & (oil.index <= cycle.end)].sum())
            row = {
                "Battery": name,
                "FromToID": well_id,
                "cycle_start": cycle.start,
                "is_startup_ramp": cycle.is_startup_ramp,
                "cycle_basis": cycle.cycle_basis,
                "cycle_oil_m3": cycle_oil,
            }
            if cycle.cycle_basis == "steam" and not cycle.is_startup_ramp:
                row.update(
                    steam_m3=cycle.steam_m3,
                    steam_lead_months=int(cycle.steam_lead_months),
                    steam_schedule=cycle.steam_schedule,
                    steam_source=SOURCE_PETRINEX,
                )
            else:
                estimate = st53_sor_for_month(st53, cycle.start) * cycle_oil
                row.update(
                    steam_m3=estimate,
                    steam_lead_months=fallback_lead,
                    steam_schedule=format_schedule([(0, estimate)]),
                    steam_source=SOURCE_ST53,
                )
            row["cycle_sor"] = row["steam_m3"] / cycle_oil if cycle_oil > 0 else float("nan")
            rows.append(row)
    return pd.DataFrame(rows)


def battery_vs_scheme(st53: pd.DataFrame) -> list[str]:
    """Calendar-year steam/oil for each battery's wells vs the ST53 scheme SOR."""
    lines = ["", "=== Battery steam/oil vs ST53 Cold Lake scheme SOR (approval 8558) ==="]
    st53 = st53.assign(year=st53["Month"].dt.year, days=st53["Month"].dt.days_in_month)
    scheme = st53.groupby("year").apply(
        lambda g: (g["steam_m3_per_day"] * g["days"]).sum() / (g["bitumen_m3_per_day"] * g["days"]).sum()
    )
    lines.append("year | " + " | ".join(TARGET_BATTERIES.values()) + " | ST53 scheme")
    for year in sorted(scheme.index):
        values = []
        for name in TARGET_BATTERIES.values():
            well_level = load_well_level(name)
            steam = load_battery_steam(name, ROOT / PROCESSED_DIR)
            oil = well_level[(well_level["ProductID"].isin(OIL_LIKE_PRODUCTS)) & (well_level["ProductionMonth"].dt.year == year)]["Volume"].sum()
            injected = steam[steam["ProductionMonth"].dt.year == year]["SteamVolume"].sum()
            values.append(f"{injected / oil:.2f}" if oil > 0 else "n/a")
        lines.append(f"{year} | " + " | ".join(values) + f" | {scheme[year]:.2f}")
    return lines


def main() -> None:
    cycles = pd.read_csv(OUTPUT_DIR / "cycles_full.csv", parse_dates=["start", "end"])
    st53 = load_st53_sor(st53_paths())
    st53.to_csv(OUTPUT_DIR / "st53_scheme_monthly.csv", index=False)
    fallback_lead = int(economics.load_config()["steam_lead_months"]["value"])

    frames, lines = [], ["=== Cycle basis and steam coverage ==="]
    for name in TARGET_BATTERIES.values():
        frame = attribute_battery(name, cycles, st53, fallback_lead)
        frames.append(frame)
        fittable = frame[~frame["is_startup_ramp"]]
        steamed = fittable[fittable["steam_source"] == SOURCE_PETRINEX]
        battery_steam = load_battery_steam(name, ROOT / PROCESSED_DIR)["SteamVolume"].sum()
        wells = fittable.groupby("FromToID")["cycle_basis"].first()
        lines.append(
            f"{name}: {(wells == 'steam').sum()} of {len(wells)} wells have their own steam in Petrinex; "
            f"{len(steamed)} of {len(fittable)} fittable cycles are steam-anchored; "
            f"they carry {steamed['steam_m3'].sum() / battery_steam:.1%} of the battery's {battery_steam:,.0f} m3 of well steam"
        )
        if len(steamed):
            lines.append(
                f"  steam-anchored cycles: median steam {steamed['steam_m3'].median():,.0f} m3, "
                f"median steam-start-to-peak {steamed['steam_lead_months'].median():.0f} months, "
                f"median cycle SOR {steamed['cycle_sor'].median():.2f}"
            )

    result = pd.concat(frames, ignore_index=True)
    result.to_csv(OUTPUT_DIR / "cycle_steam_full.csv", index=False)
    lines.extend(battery_vs_scheme(st53))

    text = "\n".join(lines)
    print(text)
    (OUTPUT_DIR / "steam_report.txt").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
