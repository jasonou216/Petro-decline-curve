"""Phase 5: full-scale economics across every high-confidence cycle.

Uses live WTI (via petro_decline.economics.load_assumptions, EIA API with a
config.yaml fallback) and everything else from config.yaml. Validated first
on a 15-cycle sample (see the Phase 5 sample run). Reports the NPV
distribution (not just an aggregate total), a well-level rollup, a price x
discount-rate sensitivity grid that includes live WTI as its own scenario
alongside fixed $50/$70/$90 cases, and a cross-check of whether negative-NPV
cycles skew toward later-cycle, lower-EUR behavior — tying back to the
Phase 4 degradation finding rather than leaving the connection implicit.

Each cycle is charged for the steam its well actually took (Petrinex, matched
in steam_attribution_full.py), at a cost per m3 built from the gas price, so
the steam cost is no longer a flat assumption per cycle.

Run with: python notebooks/economics_full.py

Also writes notebooks/output/economics_run.json: the assumptions this run used
(including the live WTI price and its date), so the website and dashboard can
read the headline price instead of parsing the text report.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from petro_decline import economics  # noqa: E402

OUTPUT_DIR = Path(__file__).resolve().parent / "output"


def report_npv_distribution(econ: pd.DataFrame) -> list[str]:
    lines = [f"=== 1. NPV distribution (all {len(econ):,} high-confidence cycles) ==="]
    lines.append(econ["NPV"].describe().to_string())

    negative = econ[econ["NPV"] < 0]
    positive = econ[econ["NPV"] >= 0]
    lines.append("")
    lines.append(f"Negative NPV: {len(negative)} cycles ({100 * len(negative) / len(econ):.1f}%)")
    lines.append(f"Non-negative NPV: {len(positive)} cycles ({100 * len(positive) / len(econ):.1f}%)")
    lines.append(f"Sum of negative NPV: ${negative['NPV'].sum():,.0f}")
    lines.append(f"Sum of positive NPV: ${positive['NPV'].sum():,.0f}")
    lines.append(f"Net total NPV: ${econ['NPV'].sum():,.0f}")
    return lines


def report_well_level(econ: pd.DataFrame) -> tuple[list[str], pd.DataFrame]:
    wells = economics.well_level_summary(econ)
    lines = ["", "=== 2. Well-level rollup ==="]
    lines.append(f"Total wells: {len(wells)}")
    negative_wells = wells[wells["total_NPV"] < 0]
    lines.append(f"Wells with negative total NPV (all their HC cycles combined): {len(negative_wells)} ({100 * len(negative_wells) / len(wells):.1f}%)")
    lines.append("")
    lines.append("Top 5 wells by total NPV:")
    lines.append(wells.head(5).to_string(index=False))
    lines.append("")
    lines.append("Bottom 5 wells by total NPV:")
    lines.append(wells.tail(5).to_string(index=False))
    return lines, wells


def report_sensitivity(cycles: pd.DataFrame, assumptions: economics.EconomicAssumptions) -> tuple[list[str], pd.DataFrame]:
    live_price = assumptions.wti_price.value
    price_scenarios = {"low_50": 50.0, "mid_70": 70.0, "high_90": 90.0, "live": live_price}
    discount_rates = [0.08, 0.10, 0.15]

    sens = economics.sensitivity_table(cycles, assumptions, price_scenarios, discount_rates)
    lines = ["", "=== 3. WTI x discount-rate sensitivity grid (full scale) ==="]
    lines.append(f"Live WTI at run time: ${live_price:.2f}/bbl (as of {assumptions.wti_price.last_updated})")
    lines.append(sens.to_string(index=False))
    return lines, sens


def report_degradation_crosscheck(econ: pd.DataFrame) -> list[str]:
    lines = ["", "=== 4. Cross-check: does negative NPV skew toward later, lower-EUR cycles? ==="]
    negative = econ[econ["NPV"] < 0]
    positive = econ[econ["NPV"] >= 0]

    for label, group in [("Negative-NPV cycles", negative), ("Non-negative-NPV cycles", positive)]:
        later_share = 100 * (group["cycle_number"] >= 3).sum() / len(group) if len(group) else float("nan")
        lines.append(
            f"{label} (n={len(group)}): median cycle_number={group['cycle_number'].median():.0f}, "
            f"{later_share:.1f}% at position 3rd+, median EUR={group['EUR'].median():.1f} m3"
        )

    lines.append("")
    lines.append("Position breakdown (share of each bucket that's negative NPV):")
    for position_label, mask in [
        ("1st", econ["cycle_number"] == 1),
        ("2nd", econ["cycle_number"] == 2),
        ("3rd+", econ["cycle_number"] >= 3),
    ]:
        bucket = econ[mask]
        neg_pct = 100 * (bucket["NPV"] < 0).sum() / len(bucket) if len(bucket) else float("nan")
        lines.append(f"  {position_label}: {(bucket['NPV'] < 0).sum()} / {len(bucket)} negative ({neg_pct:.1f}%)")

    return lines


def report_steam_cost_sensitivity(cycles: pd.DataFrame, assumptions: economics.EconomicAssumptions) -> list[str]:
    """How much the totals depend on the gas price behind the steam cost."""
    lines = ["", "=== 5. Gas price sensitivity (steam cost per m3 follows it; everything else at base case) ==="]
    lines.append("gas USD/GJ | steam $/m3 | total NPV | negative: all cycles | 1st | 2nd | 3rd+")
    for gas in [1.0, 2.0, 3.0, 4.0, 6.0]:
        gas_assumption = dataclasses.replace(assumptions.gas_price_usd_per_gj, value=gas, source="sensitivity scenario")
        scenario = dataclasses.replace(assumptions, gas_price_usd_per_gj=gas_assumption)
        econ = economics.compute_cycle_economics(cycles, scenario)
        negative = econ["NPV"] < 0
        position = econ["cycle_number"]
        shares = [negative[position == 1].mean(), negative[position == 2].mean(), negative[position >= 3].mean()]
        lines.append(
            f"{gas:>10.2f} | {scenario.steam_cost_per_m3:>10.2f} | ${econ['NPV'].sum():>15,.0f} | {negative.mean():>20.1%} | "
            + " | ".join(f"{share:.1%}" for share in shares)
        )
    return lines


def report_steam(econ: pd.DataFrame) -> list[str]:
    lines = ["", "=== 6. Steam behind the high-confidence cycles ==="]
    for source, group in econ.groupby("steam_source"):
        lines.append(
            f"{source}: {len(group)} cycles, median steam {group['steam_m3'].median():,.0f} m3, "
            f"median steam cost ${group['steam_cost'].median():,.0f}, median cycle SOR {group['cycle_sor'].median():.2f}"
        )
    lines.append("")
    lines.append("Median cycle SOR by high-confidence cycle position (Petrinex-matched steam only):")
    matched = econ[econ["steam_source"] == "petrinex"]
    lines.append(matched.groupby("hc_sequence")["cycle_sor"].agg(["median", "count"]).head(6).to_string())
    return lines


def write_run_json(assumptions: economics.EconomicAssumptions) -> None:
    fields = {f.name: getattr(assumptions, f.name) for f in dataclasses.fields(assumptions)}
    run = {
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "assumptions": {k: dataclasses.asdict(v) for k, v in fields.items()},
        "derived": {
            "wcs_price_usd_per_bbl": assumptions.wcs_price_usd_per_bbl,
            "steam_cost_usd_per_m3": assumptions.steam_cost_per_m3,
        },
    }
    (OUTPUT_DIR / "economics_run.json").write_text(json.dumps(run, indent=2), encoding="utf-8")


def main() -> None:
    assumptions = economics.load_assumptions()
    print()
    assumptions.print_summary()
    print()

    hc = pd.read_csv(OUTPUT_DIR / "high_confidence_cycles_with_eur.csv")
    steam = pd.read_csv(OUTPUT_DIR / "cycle_steam_full.csv")
    steam_cols = ["Battery", "FromToID", "cycle_start", "steam_m3", "steam_schedule", "steam_lead_months", "steam_source", "cycle_oil_m3", "cycle_sor"]
    hc = hc.merge(steam[steam_cols], on=["Battery", "FromToID", "cycle_start"], how="left", validate="one_to_one")
    if hc["steam_schedule"].isna().any():
        raise SystemExit("Some high-confidence cycles have no steam row; rerun steam_attribution_full.py after detection")
    print(f"Running economics on {len(hc)} high-confidence cycles...")
    econ = economics.compute_cycle_economics(hc, assumptions)
    econ.to_csv(OUTPUT_DIR / "decline_economics_full.csv", index=False)

    report_lines = []
    report_lines.extend(report_npv_distribution(econ))

    well_lines, wells = report_well_level(econ)
    report_lines.extend(well_lines)
    wells.to_csv(OUTPUT_DIR / "well_economics_summary.csv", index=False)

    sens_lines, sens = report_sensitivity(hc, assumptions)
    report_lines.extend(sens_lines)
    sens.to_csv(OUTPUT_DIR / "sensitivity_grid_full.csv", index=False)

    report_lines.extend(report_degradation_crosscheck(econ))
    report_lines.extend(report_steam_cost_sensitivity(hc, assumptions))
    report_lines.extend(report_steam(econ))
    write_run_json(assumptions)

    report_text = "\n".join(report_lines)
    print(report_text)
    (OUTPUT_DIR / "economics_full_report.txt").write_text(report_text, encoding="utf-8")


if __name__ == "__main__":
    main()
