// Checks the browser economics (econ.js) against the Python pipeline's committed output.
// Run from the repo root: node --test site/
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { cycleEconomics, eur } from "./econ.js";

const root = new URL("../", import.meta.url);
const meta = JSON.parse(readFileSync(new URL("site/data/meta.json", root), "utf8"));
const csv = readFileSync(new URL("notebooks/output/decline_economics_full.csv", root), "utf8").trim().split(/\r?\n/);
const header = csv[0].split(",");
const col = (name) => header.indexOf(name);

const a = {
  wti: meta.headline_wti.value,
  differential: meta.assumptions.wcs_differential.value,
  discountRate: meta.assumptions.discount_rate.value,
  opex: meta.assumptions.opex_per_bbl.value,
  gasPrice: meta.assumptions.gas_price_usd_per_gj.value,
  steamFuelGjPerM3: meta.assumptions.steam_fuel_gj_per_m3.value,
  steamOtherPerM3: meta.assumptions.steam_other_cost_per_m3.value,
  bblPerM3: meta.bbl_per_m3,
};

// Minimal CSV split that respects quoted fields (low_confidence_reason can contain commas).
const splitRow = (line) => line.match(/("([^"]|"")*"|[^,]*)(,|$)/g).slice(0, -1).map((f) => f.replace(/,$/, "").replace(/^"|"$/g, ""));
const rows = csv.slice(1).map(splitRow);
const parseSched = (text) => (text ? text.split(";").map((p) => p.split(":").map(Number)) : []);

test("every high-confidence cycle's EUR, NPV, IRR and payback match the Python pipeline", () => {
  let worstNpv = 0;
  for (const r of rows) {
    const fit = {
      model: r[col("model")],
      qi: Number(r[col("qi")]),
      di: Number(r[col("Di")]),
      b: Number(r[col("b")]),
      months: Number(r[col("duration_months")]),
      lead: Number(r[col("steam_lead_months")]),
      sched: parseSched(r[col("steam_schedule")]),
    };
    const js = cycleEconomics(fit, a);
    const pyNpv = Number(r[col("NPV")]);
    worstNpv = Math.max(worstNpv, Math.abs(js.npv - pyNpv));
    assert.ok(Math.abs(js.npv - pyNpv) < 0.01, `NPV ${js.npv} vs ${pyNpv}`);
    assert.ok(Math.abs(eur(fit) - Number(r[col("EUR")])) < 1e-6 * Math.max(1, Number(r[col("EUR")])));

    const pyIrr = r[col("IRR")] === "" ? NaN : Number(r[col("IRR")]);
    if (Number.isNaN(pyIrr)) assert.ok(Number.isNaN(js.irr));
    else assert.ok(Math.abs(js.irr - pyIrr) <= 1e-6 * Math.max(1, Math.abs(pyIrr)), `IRR ${js.irr} vs ${pyIrr}`);

    const pyPayback = r[col("payback_months")] === "" ? NaN : Number(r[col("payback_months")]);
    if (Number.isNaN(pyPayback)) assert.ok(Number.isNaN(js.payback));
    else assert.equal(js.payback, pyPayback);
  }
  console.log(`${rows.length} cycles checked, worst NPV difference $${worstNpv.toFixed(6)}`);
});
