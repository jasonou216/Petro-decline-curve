// Browser port of the parts of src/petro_decline that the site recomputes:
// decline.predict and economics.cycle_cash_flows / npv / irr / payback_months.
// Kept line-for-line with the Python so the numbers match; econ.test.mjs checks
// every committed high-confidence cycle against decline_economics_full.csv.

export function predict(t, model, qi, di, b) {
  if (model === "exponential") return qi * Math.exp(-di * t);
  if (model === "harmonic") return qi / (1 + di * t);
  if (model === "hyperbolic") return qi / Math.pow(1 + b * di * t, 1 / b);
  return NaN;
}

// USD per m3 (cold-water-equivalent) of steam: fuel gas burned plus a non-fuel charge.
export function steamCostPerM3(a) {
  return a.steamFuelGjPerM3 * a.gasPrice + a.steamOtherPerM3;
}

// fit = { model, qi, di, b, months, lead, sched: [[monthsAfterFirstSteam, m3], ...] }
// a   = { wti, differential, discountRate, opex, gasPrice, steamFuelGjPerM3, steamOtherPerM3, bblPerM3 }
// Index 0 is the first steam month; oil starts at index `lead` (the cycle's peak).
export function cashFlows(fit, a) {
  const lead = Math.round(fit.lead);
  const netPerBbl = a.wti - a.differential - a.opex;
  const flows = new Array(lead + fit.months).fill(0);
  for (let t = 0; t < fit.months; t++) {
    flows[lead + t] = predict(t, fit.model, fit.qi, fit.di, fit.b) * a.bblPerM3 * netPerBbl;
  }
  const perM3 = steamCostPerM3(a);
  for (const [offset, m3] of fit.sched) flows[offset] -= m3 * perM3;
  return flows;
}

export function eur(fit) {
  let total = 0;
  for (let t = 0; t < fit.months; t++) total += predict(t, fit.model, fit.qi, fit.di, fit.b);
  return total;
}

function npvAtMonthly(flows, monthly) {
  let total = 0;
  for (let i = 0; i < flows.length; i++) total += flows[i] / Math.pow(1 + monthly, i);
  return total;
}

export function monthlyRate(annual) {
  return Math.pow(1 + annual, 1 / 12) - 1;
}

export function npv(flows, annualRate) {
  return npvAtMonthly(flows, monthlyRate(annualRate));
}

// Annualized IRR, NaN if the flows never change sign or no root in [-0.99, 10] per month
// (same bracket as scipy.optimize.brentq in economics.irr).
export function irr(flows) {
  if (flows.every((v) => v <= 0) || flows.every((v) => v >= 0)) return NaN;
  let lo = -0.99, hi = 10.0;
  let fLo = npvAtMonthly(flows, lo), fHi = npvAtMonthly(flows, hi);
  if (Math.sign(fLo) === Math.sign(fHi)) return NaN;
  for (let i = 0; i < 200; i++) {
    const mid = (lo + hi) / 2;
    const fMid = npvAtMonthly(flows, mid);
    if (Math.sign(fMid) === Math.sign(fLo)) { lo = mid; fLo = fMid; } else { hi = mid; }
    if (hi - lo < 1e-12) break;
  }
  return Math.pow(1 + (lo + hi) / 2, 12) - 1;
}

export function paybackMonths(flows) {
  let cumulative = 0;
  for (let i = 0; i < flows.length; i++) {
    cumulative += flows[i];
    if (cumulative >= 0) return i;
  }
  return NaN;
}

export function cycleEconomics(fit, a) {
  const flows = cashFlows(fit, a);
  const steamCost = fit.sched.reduce((s, [, m3]) => s + m3, 0) * steamCostPerM3(a);
  return { npv: npv(flows, a.discountRate), irr: irr(flows), payback: paybackMonths(flows), steamCost };
}
