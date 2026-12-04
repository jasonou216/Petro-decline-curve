import { predict, cycleEconomics, steamCostPerM3 } from "./econ.js";

const MIN_WELLS_FOR_MEDIAN = 15;
const LIST_LIMIT = 500;
const PAGE = 100;
const state = {
  meta: null,
  batteries: [],
  wells: new Map(), // id -> { well, b }
  view: "home",
  ov: { battery: "all" },
  wl: { battery: 0, query: "", sort: "npv", steamed: false, multi: false, id: null, tab: "production" },
  cy: { battery: "all", basis: "", conf: "hc", sort: { key: "npv", dir: -1 }, page: 0 },
  sc: { battery: "all", sort: { key: "flagRank", dir: -1 } },
};

// ---------- formatting ----------
const nf0 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const fmtInt = (v) => (v == null || Number.isNaN(v) ? "–" : nf0.format(Math.round(v)));
function fmtMoney(v, digits = 2) {
  if (v == null || Number.isNaN(v)) return "–";
  const a = Math.abs(v), s = v < 0 ? "−$" : "$";
  if (a >= 1e9) return `${s}${(a / 1e9).toFixed(digits)}B`;
  if (a >= 1e6) return `${s}${(a / 1e6).toFixed(digits)}M`;
  if (a >= 1e3) return `${s}${(a / 1e3).toFixed(0)}k`;
  return `${s}${a.toFixed(0)}`;
}
function fmtVol(v) {
  if (v == null || Number.isNaN(v)) return "–";
  if (v >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
  if (v >= 1e4) return `${(v / 1e3).toFixed(1)}k`;
  return nf0.format(Math.round(v));
}
const fmtNum = (v, d = 2) => (v == null || Number.isNaN(v) ? "–" : Number(v).toFixed(d));
const fmtPct = (v, d = 0) => (v == null || Number.isNaN(v) ? "–" : `${Number(v).toFixed(d)}%`);
function fmtIrr(irr, npv) {
  if (irr == null || Number.isNaN(irr)) return npv >= 0 ? "n/a (never negative)" : "n/a (never profitable)";
  if (irr > 5) return ">500%";
  return `${(irr * 100).toFixed(0)}%`;
}
function fmtMonth(ym) {
  if (!ym) return "–";
  const [y, m] = ym.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString("en-US", { month: "short", year: "numeric", timeZone: "UTC" });
}
function addMonths(ym, k) {
  const [y, m] = ym.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + k, 1));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}
const iso = (ym) => `${ym}-01`;
const el = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstElementChild; };
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const $ = (id) => document.getElementById(id);
const median = (xs) => { const v = xs.filter((x) => x != null && !Number.isNaN(x)).sort((a, b) => a - b); if (!v.length) return null; const m = v.length >> 1; return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2; };
const shortName = (name) => name.split(" ")[0];

// ---------- theme + charts ----------
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const batteryColor = (i) => css(i === 0 ? "--series-1" : "--series-2");
const plotConfig = { displayModeBar: false, responsive: true };

function baseLayout(extra = {}) {
  const { xaxis = {}, yaxis = {}, ...rest } = extra;
  return {
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    font: { family: css("--font"), color: css("--ink-2"), size: 11 },
    margin: { l: 54, r: 12, t: 8, b: 30 },
    hoverlabel: { bgcolor: css("--surface"), bordercolor: css("--line"), font: { color: css("--ink"), size: 12 } },
    xaxis: { gridcolor: css("--grid"), linecolor: css("--axis"), zeroline: false, ...xaxis },
    yaxis: { gridcolor: css("--grid"), linecolor: css("--axis"), zerolinecolor: css("--axis"), rangemode: "tozero", tickformat: "~s", ...yaxis },
    showlegend: false,
    ...rest,
  };
}
const legendTop = () => ({ showlegend: true, legend: { orientation: "h", x: 0, y: 1.02, yanchor: "bottom", font: { color: css("--ink"), size: 11 } } });
function plot(id, traces, layout) {
  const node = typeof id === "string" ? $(id) : id;
  if (node && window.Plotly) window.Plotly.react(node, traces, layout, plotConfig);
}

function download(filename, rows) {
  const csv = rows.map((r) => r.map((v) => {
    const s = v == null ? "" : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  }).join(",")).join("\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function segmented(boxId, options, current, onPick) {
  const box = $(boxId);
  box.replaceChildren(...options.map(([value, label, color]) => {
    const btn = el(`<button type="button" role="radio" aria-checked="${value === current}">${color ? `<span class="swatch" style="background:${color}"></span>` : ""}${esc(label)}</button>`);
    btn.addEventListener("click", () => onPick(value));
    return btn;
  }));
}
const batteryOptions = (withAll) => [
  ...(withAll ? [["all", "All batteries"]] : []),
  ...state.batteries.map((b, i) => [i, shortName(b.battery), batteryColor(i)]),
];
const selectedBatteries = (choice) => state.batteries.map((b, i) => [b, i]).filter(([, i]) => choice === "all" || choice === i);

function kpis(boxId, items) {
  $(boxId).replaceChildren(...items.map(([k, v, s]) => el(`<div class="kpi"><div class="k" title="${esc(k)}">${esc(k)}</div><div class="v">${v}</div><div class="s" title="${esc(s || "")}">${esc(s || "")}</div></div>`)));
}

// Sortable grid: columns = [{ key, label, cls, fmt(row) }]
function renderGrid(tableId, columns, rows, sort, onSort, rowAttrs = () => "") {
  const table = $(tableId);
  const head = `<thead><tr>${columns.map((c) => `<th class="${c.cls || ""}" data-key="${c.key}" ${sort.key === c.key ? `aria-sort="${sort.dir > 0 ? "ascending" : "descending"}"` : ""}>${esc(c.label)}</th>`).join("")}</tr></thead>`;
  const body = `<tbody>${rows.map((r) => `<tr ${rowAttrs(r)}>${columns.map((c) => `<td class="${c.cls || ""}">${c.fmt ? c.fmt(r) : esc(r[c.key])}</td>`).join("")}</tr>`).join("")}</tbody>`;
  table.innerHTML = head + body;
  table.querySelectorAll("th[data-key]").forEach((th) => th.addEventListener("click", () => {
    const key = th.dataset.key;
    onSort(sort.key === key ? { key, dir: -sort.dir } : { key, dir: key === "id" || key === "battery" ? 1 : -1 });
  }));
}
function sortRows(rows, { key, dir }) {
  return rows.slice().sort((a, b) => {
    const x = a[key], y = b[key];
    if (x == null && y == null) return 0;
    if (x == null) return 1;
    if (y == null) return -1;
    return (typeof x === "string" ? x.localeCompare(y) : x - y) * dir;
  });
}

// ---------- assumptions ----------
function baseAssumptions() {
  const a = state.meta.assumptions;
  return {
    wti: state.meta.headline_wti.value,
    differential: a.wcs_differential.value,
    discountRate: a.discount_rate.value,
    opex: a.opex_per_bbl.value,
    gasPrice: a.gas_price_usd_per_gj.value,
    steamFuelGjPerM3: a.steam_fuel_gj_per_m3.value,
    steamOtherPerM3: a.steam_other_cost_per_m3.value,
    bblPerM3: state.meta.bbl_per_m3,
  };
}

// ======================================================================
// Asset overview
// ======================================================================
function renderOverview() {
  const { meta } = state;
  const choice = state.ov.battery;
  segmented("ov-battery", batteryOptions(true), choice, (v) => { state.ov.battery = v; renderOverview(); });

  const picked = selectedBatteries(choice);
  const metas = picked.map(([, i]) => meta.batteries[i]);
  const sum = (k) => metas.reduce((s, b) => s + (b.stats[k] || 0), 0);
  const f2s = choice === "all" ? meta.first_to_second_all : meta.batteries[choice].first_to_second;
  const sorVals = picked.flatMap(([b]) => b.wells.flatMap((w) => w.fits.filter((f) => f.src === "own" && f.sor != null).map((f) => f.sor)));
  const downtime = picked.reduce((s, [b]) => s + b.wells.reduce((t, w) => t + w.down.length, 0), 0);
  kpis("ov-kpis", [
    ["Wells analyzed", fmtInt(sum("wells")), metas.map((b) => `${shortName(b.name)} ${fmtInt(b.stats.wells)}`).join(" · ")],
    ["Own steam in Petrinex", fmtInt(sum("steamed_wells")), `${fmtPct((100 * sum("steamed_wells")) / sum("wells"))} of analyzed wells`],
    ["Steam-anchored cycles", fmtInt(sum("steam_anchored_cycles")), "cycle = one steam episode"],
    ["High-confidence cycles", fmtInt(sum("hc_cycles")), "fitted and priced"],
    ["Median cycle SOR", fmtNum(median(sorVals)), "steam-anchored cycles, m³/m³"],
    ["Peak lower on 2nd cycle", fmtPct(f2s.qi_down_pct), `${fmtInt(f2s.wells)} wells with 2 HC cycles`],
    ["Modelled NPV", fmtMoney(sum("npv")), `WTI $${meta.headline_wti.value}, gas $${meta.assumptions.gas_price_usd_per_gj.value}/GJ`],
    ["Downtime months masked", fmtInt(downtime), "low hours, no steam nearby"],
  ]);

  // monthly oil / steam / SOR
  const oilTraces = [], steamTraces = [], sorTraces = [];
  for (const [b, i] of picked) {
    const x = b.monthly.map((r) => iso(r.m));
    const name = shortName(b.battery);
    oilTraces.push({ x, y: b.monthly.map((r) => r.oil), name, type: "scatter", mode: "lines", line: { color: batteryColor(i), width: 2 },
      hovertemplate: `${name} %{x|%b %Y}: %{y:,.0f} m³<extra></extra>` });
    steamTraces.push({ x, y: b.monthly.map((r) => r.steam), name, type: "bar", marker: { color: batteryColor(i) },
      hovertemplate: `${name} %{x|%b %Y}: %{y:,.0f} m³<extra></extra>` });
    const sor = b.monthly.map((_, k) => {
      const win = b.monthly.slice(Math.max(0, k - 11), k + 1);
      const oil = win.reduce((s, r) => s + r.oil, 0), st = win.reduce((s, r) => s + r.steam, 0);
      return k >= 11 && oil > 0 ? st / oil : null;
    });
    sorTraces.push({ x, y: sor, name: `${name} producers`, type: "scatter", mode: "lines", line: { color: batteryColor(i), width: 2 },
      hovertemplate: `${name} %{x|%b %Y}: %{y:.2f}<extra></extra>` });
  }
  const ref = state.batteries[0].monthly;
  const schemeX = [], schemeY = [];
  ref.forEach((r) => { if (r.schemeSor != null) { schemeX.push(iso(r.m)); schemeY.push(r.schemeSor); } });
  sorTraces.push({ x: schemeX, y: schemeY, name: "ST53 Cold Lake scheme", type: "scatter", mode: "lines",
    line: { color: css("--ink-2"), width: 2, dash: "dash" }, hovertemplate: "Scheme %{x|%b %Y}: %{y:.2f}<extra></extra>" });

  plot("ov-oil", oilTraces, baseLayout({ ...legendTop(), margin: { l: 54, r: 12, t: 26, b: 30 }, hovermode: "x unified" }));
  plot("ov-steam", steamTraces, baseLayout({ ...legendTop(), margin: { l: 54, r: 12, t: 26, b: 30 }, barmode: "stack", bargap: 0.15 }));
  plot("ov-sor", sorTraces, baseLayout({ ...legendTop(), margin: { l: 44, r: 12, t: 46, b: 30 }, yaxis: { tickformat: ".1f" } }));

  // medians by position
  for (const [id, key] of [["ov-qi", "qi"], ["ov-eur", "EUR"]]) {
    const traces = picked.map(([b, i]) => {
      const rows = b.medians.filter((r) => r.wells >= MIN_WELLS_FOR_MEDIAN);
      return { x: rows.map((r) => r.hc_sequence), y: rows.map((r) => r[key]), customdata: rows.map((r) => r.wells), name: shortName(b.battery),
        type: "scatter", mode: "lines+markers", line: { color: batteryColor(i), width: 2 },
        marker: { size: 8, color: batteryColor(i), line: { color: css("--surface"), width: 2 } },
        hovertemplate: `${shortName(b.battery)} cycle %{x}: %{y:,.0f}<br>%{customdata} wells<extra></extra>` };
    });
    plot(id, traces, baseLayout({ ...legendTop(), margin: { l: 54, r: 12, t: 26, b: 34 },
      xaxis: { dtick: 1, title: { text: "High-confidence cycle position", font: { size: 11 } } } }));
  }

  // summary table
  const cols = [
    ["Battery", (b) => `<span class="swatch" style="background:${batteryColor(meta.batteries.indexOf(b))}"></span> ${esc(b.name)}`, "l"],
    ["Facility", (b) => `<span class="uwi">${b.facility_id}</span>`, "l"],
    ["Wells", (b) => fmtInt(b.stats.wells)],
    ["Own steam", (b) => fmtInt(b.stats.steamed_wells)],
    ["Steam-anchored cycles", (b) => fmtInt(b.stats.steam_anchored_cycles)],
    ["HC cycles", (b) => fmtInt(b.stats.hc_cycles)],
    ["Median steam / cycle, m³", (b) => fmtInt(b.stats.median_steam_per_cycle_m3)],
    ["Median cycle SOR", (b) => fmtNum(b.stats.median_cycle_sor)],
    ["EUR (HC), m³", (b) => fmtVol(b.stats.eur_m3)],
    ["Modelled NPV", (b) => fmtMoney(b.stats.npv)],
    ["Negative-NPV cycles", (b) => fmtPct(b.stats.cycles_negative_pct, 1)],
    ["Left out", (b) => esc(Object.entries(b.excluded).map(([k, n]) => `${n} ${k}`).join(", ") || "–"), "l"],
  ];
  $("ov-table").innerHTML = `<thead><tr>${cols.map(([h, , c]) => `<th class="${c || ""}">${h}</th>`).join("")}</tr></thead>
    <tbody>${metas.map((b) => `<tr>${cols.map(([, f, c]) => `<td class="${c || ""}">${f(b)}</td>`).join("")}</tr>`).join("")}</tbody>`;
}

// ======================================================================
// Well analysis
// ======================================================================
function visibleWells() {
  const { query, steamed, multi, sort } = state.wl;
  const q = query.trim().toUpperCase();
  const wells = state.batteries[state.wl.battery].wells.filter((w) =>
    (!q || w.id.includes(q)) && (!steamed || w.basis === "steam") && (!multi || w.hcCycles >= 2));
  return wells.sort((a, b) => (sort === "id" ? a.id.localeCompare(b.id) : (b[sort] ?? 0) - (a[sort] ?? 0)));
}

function renderWellBrowser() {
  segmented("wl-battery", batteryOptions(false), state.wl.battery, (v) => { state.wl.battery = v; renderWellBrowser(); });
  const wells = visibleWells();
  $("wl-count").textContent = `${fmtInt(wells.length)} wells`;
  const list = $("wl-list");
  list.replaceChildren(...wells.slice(0, LIST_LIMIT).map((w) => {
    const li = el(`<li><button type="button" aria-current="${w.id === state.wl.id}" title="${w.id}">
      <span class="uwi">${w.id}</span><span class="n">${w.hcCycles}</span><span class="n ${w.npv < 0 ? "neg" : ""}">${fmtMoney(w.npv, 1)}</span></button></li>`);
    li.firstElementChild.addEventListener("click", () => { location.hash = `#/well/${encodeURIComponent(w.id)}`; });
    return li;
  }));
  if (wells.length > LIST_LIMIT) list.append(el(`<li class="more">Showing ${LIST_LIMIT} of ${fmtInt(wells.length)}. Filter by UWI to narrow down.</li>`));
}

function renderWellPane() {
  const pane = $("well-pane");
  const entry = state.wells.get(state.wl.id);
  if (!entry) {
    pane.replaceChildren(el(`<div class="panel empty">Select a well from the browser. Tick <b>Own steam in Petrinex</b> to see wells whose cycles are anchored on their measured steam.</div>`));
    return;
  }
  const { well, b: bi } = entry;
  const battery = state.batteries[bi];
  const fitted = well.fits.filter((f) => f.model);
  const producing = well.up.filter((u, k) => u != null && well.oil[k] > 0);
  const chips = [
    `<span class="chip"><span class="swatch" style="background:${batteryColor(bi)}"></span>${esc(battery.battery)}</span>`,
    well.basis === "steam" ? `<span class="chip">Steam-anchored cycles</span>` : `<span class="chip" title="No steam reported through this wellbore 2022 onward">Peak-inferred cycles</span>`,
    well.newInWindow ? `<span class="chip" title="First reported after mid-2022">New in data window</span>` : "",
    well.redrill ? `<span class="chip" title="UWI event suffix isn't 00">Sidetrack / re-entry</span>` : "",
  ].join("");

  const head = el(`<section class="panel">
    <div class="well-head"><span class="uwi">${well.id}</span><div class="chips">${chips}</div>
      <div class="actions"><button class="btn" type="button" data-act="copy">Copy link</button><button class="btn" type="button" data-act="csv">Export monthly CSV</button></div></div>
  </section>`);
  head.querySelector('[data-act="copy"]').addEventListener("click", async (e) => {
    await navigator.clipboard?.writeText(location.href);
    e.target.textContent = "Copied";
    setTimeout(() => (e.target.textContent = "Copy link"), 1500);
  });
  head.querySelector('[data-act="csv"]').addEventListener("click", () => download(`${well.id}_monthly.csv`, [
    ["month", "oil_m3", "uptime", "steam_m3_cwe", "downtime_masked"],
    ...well.oil.map((v, k) => { const m = addMonths(well.start, k); return [m, v, well.up[k], well.steamM[k], well.down.includes(m) ? 1 : 0]; }),
  ]));

  const kpiBox = el(`<div class="kpis"></div>`);
  kpiBox.id = "wp-kpis";
  const tabs = el(`<section class="panel">
    <div class="tabs" role="tablist">
      <button role="tab" data-tab="production">Production &amp; steam</button>
      <button role="tab" data-tab="economics">Cycle economics</button>
      <button role="tab" data-tab="fits">Decline fits</button>
    </div>
    <div class="tabpanel" data-panel="production"></div>
    <div class="tabpanel" data-panel="economics"></div>
    <div class="tabpanel" data-panel="fits"></div>
  </section>`);
  pane.replaceChildren(head, kpiBox, tabs);
  kpis("wp-kpis", [
    ["High-confidence cycles", `${well.hcCycles}`, `of ${fitted.length} fitted`],
    ["Steam injected", fmtVol(well.steamTotal), well.steamTotal ? "m³ CWE, 2022 onward" : "none through this wellbore"],
    ["EUR, HC cycles", fmtVol(well.eur), "m³"],
    ["Modelled NPV", fmtMoney(well.npv), "high-confidence cycles"],
    ["Median uptime", fmtPct(100 * (median(producing) ?? NaN)), "producing months"],
    ["Downtime months", `${well.down.length}`, "masked from fits"],
  ]);

  const select = (tab) => {
    state.wl.tab = tab;
    tabs.querySelectorAll("[role=tab]").forEach((t) => t.setAttribute("aria-selected", t.dataset.tab === tab));
    tabs.querySelectorAll(".tabpanel").forEach((p) => (p.hidden = p.dataset.panel !== tab));
    const panel = tabs.querySelector(`[data-panel="${tab}"]`);
    if (tab === "production") renderProductionTab(panel, well, battery);
    if (tab === "economics") renderEconomicsTab(panel, well, battery, bi);
    if (tab === "fits") renderFitsTab(panel, well);
  };
  tabs.querySelectorAll("[role=tab]").forEach((t) => t.addEventListener("click", () => select(t.dataset.tab)));
  select(state.wl.tab);
}

function renderProductionTab(panel, well, battery) {
  panel.innerHTML = `<div class="legend">
      <span><i class="dot" style="background:${css("--raw")}"></i>Observed oil</span>
      <span><i style="border-color:${css("--good")}"></i>High-confidence fit</span>
      <span><i style="border-color:${css("--warning")}"></i>Low-confidence fit</span>
      <span><i class="dash" style="border-color:${css("--ink-2")}"></i>Cycle start</span>
      <span><i class="block" style="background:${css("--series-3")}"></i>Steam injected</span>
      <span><i style="border-color:${css("--ink-2")}"></i>Uptime</span>
      <span><i class="block" style="background:${css("--surface-3")}"></i>Outage / downtime month</span>
    </div><div class="chart tall" id="wp-prod"></div>`;
  const x = well.oil.map((_, k) => iso(addMonths(well.start, k)));
  const traces = [
    { x, y: well.oil, type: "scatter", mode: "lines+markers", name: "Observed oil", line: { color: css("--raw"), width: 1 },
      marker: { size: 4, color: css("--raw") }, hovertemplate: "%{x|%b %Y}: %{y:,.0f} m³ oil<extra></extra>" },
    { x, y: well.steamM, type: "bar", name: "Steam", yaxis: "y2", marker: { color: css("--series-3") },
      hovertemplate: "%{x|%b %Y}: %{y:,.0f} m³ steam<extra></extra>" },
    { x, y: well.up.map((u) => (u == null ? null : 100 * u)), type: "scatter", mode: "lines", name: "Uptime", yaxis: "y3",
      line: { color: css("--ink-2"), width: 1.5, shape: "hv" }, hovertemplate: "%{x|%b %Y}: %{y:.0f}% uptime<extra></extra>" },
  ];
  const shapes = [];
  const shade = (m) => shapes.push({ type: "rect", xref: "x", yref: "paper", x0: iso(m), x1: iso(addMonths(m, 1)), y0: 0, y1: 1,
    fillcolor: css("--surface-3"), line: { width: 0 }, layer: "below" });
  battery.outages.forEach(shade);
  well.down.forEach(shade);
  for (const f of well.fits) {
    shapes.push({ type: "line", xref: "x", yref: "paper", x0: iso(f.start), x1: iso(f.start), y0: 0, y1: 1, line: { color: css("--ink-3"), width: 1, dash: "dot" } });
    if (!f.model) continue;
    const t = Array.from({ length: f.months }, (_, i) => i);
    traces.push({ x: t.map((i) => iso(addMonths(f.start, i))), y: t.map((i) => predict(i, f.model, f.qi, f.di, f.b)), type: "scatter", mode: "lines",
      line: { color: f.low ? css("--warning") : css("--good"), width: 2.5 }, name: `Cycle ${f.n}`,
      hovertemplate: `Cycle ${f.n} · ${f.model} · R² ${fmtNum(f.r2)}<br>${f.low ? "Low" : "High"} confidence${f.steam ? ` · steam ${fmtInt(f.steam)} m³` : ""}<br>fit %{y:,.0f} m³<extra></extra>` });
  }
  const annotations = [
    ...well.fits.map((f) => ({ x: iso(f.start), y: 1, xref: "x", yref: "paper", yanchor: "bottom", text: String(f.n), showarrow: false, font: { size: 10, color: css("--ink-2") } })),
    ...[["Oil, m³/mo", 1], ["Steam, m³", 0.37], ["Uptime %", 0.13]].map(([text, y]) => ({ x: 0, xref: "paper", y, yref: "paper", xanchor: "left", yanchor: "top", text, showarrow: false, font: { size: 10, color: css("--ink-3") } })),
  ];
  const ax = { gridcolor: css("--grid"), linecolor: css("--axis"), zerolinecolor: css("--axis"), rangemode: "tozero", tickformat: "~s" };
  plot("wp-prod", traces, baseLayout({
    shapes, annotations, hovermode: "closest", margin: { l: 50, r: 12, t: 16, b: 28 },
    yaxis: { ...ax, domain: [0.44, 1] },
    yaxis2: { ...ax, domain: [0.2, 0.38] },
    yaxis3: { ...ax, domain: [0, 0.14], range: [0, 105], tickvals: [0, 50, 100], tickformat: "" },
  }));
}

function renderEconomicsTab(panel, well, battery, bi) {
  const hc = well.fits.filter((f) => f.hc != null).sort((a, b) => a.hc - b.hc);
  if (!hc.length) {
    panel.innerHTML = `<p class="muted">No high-confidence cycles, so nothing is priced for this well. The Decline fits tab shows why each fit was rated low confidence.</p>`;
    return;
  }
  const d = baseAssumptions();
  const latest = state.meta.latest_wti;
  const sliders = [
    ["wti", "WTI", 20, 150, 0.01, (v) => `$${v.toFixed(2)}/bbl`],
    ["discountRate", "Discount rate", 0, 0.3, 0.005, (v) => `${(v * 100).toFixed(1)}%`],
    ["gasPrice", "Gas (steam fuel)", 0, 10, 0.05, (v) => `$${v.toFixed(2)}/GJ`],
    ["opex", "Opex", 5, 35, 0.5, (v) => `$${v.toFixed(1)}/bbl`],
  ];
  panel.innerHTML = `
    <div class="assume">${sliders.map(([k, label, min, max, step, f]) => `
      <div><label for="s-${k}">${label} <output id="o-${k}">${f(d[k])}</output></label>
      <input id="s-${k}" type="range" min="${min}" max="${max}" step="${step}" value="${d[k]}"></div>`).join("")}</div>
    <div class="totals"><span class="big" id="wi-total"></span><span class="muted" id="wi-delta"></span>
      <span class="muted" id="wi-steam"></span>
      <span class="actions"><button class="btn" type="button" id="wi-latest" title="${esc(latest.source)}">Use latest WTI ($${latest.value}, ${esc(latest.as_of)})</button>
      <button class="btn" type="button" id="wi-reset">Reset</button></span></div>
    <div class="table-wrap"><table class="grid-table"><thead><tr><th>Cycle</th><th class="l">Peak</th><th class="l">Steam basis</th><th>Steam, m³</th><th>Lead, mo</th>
      <th>Cycle SOR</th><th>EUR, m³</th><th>Steam cost</th><th>NPV</th><th>IRR</th><th>Payback</th></tr></thead><tbody id="wi-body"></tbody></table></div>
    <p class="foot muted">WCS differential $${d.differential}/bbl fixed. Steam: ${state.meta.assumptions.steam_fuel_gj_per_m3.value} GJ/m³ × gas price + $${d.steamOtherPerM3}/m³ non-fuel.
      "Own" = this well's Petrinex steam episode; "ST53" = scheme SOR × cycle oil (no steam through this wellbore).</p>
    ${hc.length >= 2 ? `<div class="grid g3"><div class="chart short" id="deg-qi"></div><div class="chart short" id="deg-eur"></div><div class="chart short" id="deg-npv"></div></div>
      <div class="legend"><span><i class="block" style="background:${batteryColor(bi)}"></i>This well, by high-confidence cycle</span><span><i class="dash" style="border-color:${css("--ink-2")}"></i>${esc(shortName(battery.battery))} median at that position</span></div>` : ""}`;

  const base = hc.reduce((s, f) => s + f.npv, 0);
  const update = () => {
    const a = { ...d };
    for (const [k, , , , , f] of sliders) { a[k] = Number(panel.querySelector(`#s-${k}`).value); panel.querySelector(`#o-${k}`).textContent = f(a[k]); }
    let total = 0, steamCost = 0;
    panel.querySelector("#wi-body").innerHTML = hc.map((f) => {
      const r = cycleEconomics(f, a);
      total += r.npv; steamCost += r.steamCost;
      return `<tr><td>${f.n}</td><td class="l">${fmtMonth(f.start)}</td><td class="l">${f.src === "own" ? "Own (Petrinex)" : "ST53 allocation"}</td>
        <td>${fmtInt(f.steam)}</td><td>${f.lead}</td><td>${fmtNum(f.sor)}</td><td>${fmtInt(f.eur)}</td><td>${fmtMoney(r.steamCost)}</td>
        <td class="${r.npv < 0 ? "neg" : ""}">${fmtMoney(r.npv)}</td><td>${fmtIrr(r.irr, r.npv)}</td><td>${Number.isNaN(r.payback) ? "not in cycle" : `${r.payback} mo`}</td></tr>`;
    }).join("");
    panel.querySelector("#wi-total").textContent = fmtMoney(total);
    const delta = total - base;
    panel.querySelector("#wi-delta").textContent = Math.abs(delta) < 1 ? "at base assumptions" : `${delta > 0 ? "+" : "−"}${fmtMoney(Math.abs(delta))} vs base ${fmtMoney(base)}`;
    panel.querySelector("#wi-steam").textContent = `steam $${steamCostPerM3(a).toFixed(2)}/m³ · total steam cost ${fmtMoney(steamCost)}`;
  };
  panel.querySelector(".assume").addEventListener("input", update);
  panel.querySelector("#wi-reset").addEventListener("click", () => { for (const [k] of sliders) panel.querySelector(`#s-${k}`).value = d[k]; update(); });
  panel.querySelector("#wi-latest").addEventListener("click", () => { panel.querySelector("#s-wti").value = latest.value; update(); });
  update();

  if (hc.length >= 2) {
    const color = batteryColor(bi);
    const med = battery.medians.filter((r) => r.hc_sequence <= hc[hc.length - 1].hc);
    for (const [id, key, mk, title, fmt] of [["deg-qi", "qi", "qi", "Peak rate qi, m³/mo", ",.0f"], ["deg-eur", "eur", "EUR", "EUR, m³", ",.0f"], ["deg-npv", "npv", "NPV", "NPV, USD", "$,.3s"]]) {
      plot(id, [
        { x: hc.map((f) => f.hc), y: hc.map((f) => f[key]), type: "bar", marker: { color }, name: "This well", hovertemplate: `Cycle %{x}: %{y:${fmt}}<extra>This well</extra>` },
        { x: med.map((r) => r.hc_sequence), y: med.map((r) => r[mk]), type: "scatter", mode: "lines+markers", name: "Median",
          line: { color: css("--ink-2"), dash: "dash", width: 2 }, marker: { size: 8, color: css("--ink-2") }, hovertemplate: `Median, cycle %{x}: %{y:${fmt}}<extra></extra>` },
      ], baseLayout({ title: { text: title, font: { size: 11, color: css("--ink") }, x: 0, xanchor: "left", y: 0.98 }, margin: { l: 48, r: 8, t: 24, b: 26 },
        bargap: 0.4, xaxis: { dtick: 1 }, yaxis: { tickformat: key === "npv" ? "$~s" : "~s" } }));
    }
  }
}

function renderFitsTab(panel, well) {
  panel.innerHTML = `<div class="table-wrap"><table class="grid-table"><thead><tr><th>Cycle</th><th class="l">Peak</th><th>Months</th><th class="l">Model</th>
    <th>qi</th><th>Di</th><th>b</th><th>R²</th><th class="l">Confidence</th><th>Steam, m³</th><th>SOR</th><th class="l">Why low</th></tr></thead><tbody>
    ${well.fits.map((f) => `<tr><td>${f.n}</td><td class="l">${fmtMonth(f.start)}</td><td>${f.months}</td><td class="l">${f.model ?? "none converged"}</td>
      <td>${f.qi != null ? fmtInt(f.qi) : "–"}</td><td>${fmtNum(f.di, 3)}</td><td>${fmtNum(f.b)}</td><td>${fmtNum(f.r2)}</td>
      <td class="l"><span class="flag ${f.low ? "warn" : "ok"}">${f.low ? "Low" : "High"}</span></td>
      <td>${f.src === "own" ? fmtInt(f.steam) : "–"}</td><td>${f.src === "own" ? fmtNum(f.sor) : "–"}</td><td class="l muted">${esc(f.why)}</td></tr>`).join("")}
    </tbody></table></div>`;
}

// ======================================================================
// Cycle register
// ======================================================================
let cycleCache = null;
function allCycles() {
  if (cycleCache) return cycleCache;
  cycleCache = state.batteries.flatMap((b, bi) => b.wells.flatMap((w) => w.fits.map((f) => ({
    id: w.id, bi, battery: shortName(b.battery), n: f.n, start: f.start, months: f.months, basis: w.basis === "steam" && f.src === "own" ? "steam" : "peak",
    model: f.model, qi: f.qi, di: f.di, b: f.b, r2: f.r2, low: f.low, hc: f.hc, steam: f.steam, src: f.src, sor: f.src === "own" ? f.sor : null,
    eur: f.eur, npv: f.npv, irr: f.irr,
  }))));
  return cycleCache;
}
function filteredCycles() {
  const { battery, basis, conf } = state.cy;
  return allCycles().filter((c) => (battery === "all" || c.bi === battery) && (!basis || c.basis === basis)
    && (!conf || (conf === "hc" ? !c.low : c.low)));
}
const cycleColumns = [
  { key: "id", label: "UWI", cls: "l", fmt: (r) => `<span class="uwi">${r.id}</span>` },
  { key: "battery", label: "Battery", cls: "l" },
  { key: "n", label: "Cycle" },
  { key: "start", label: "Peak", cls: "l", fmt: (r) => fmtMonth(r.start) },
  { key: "months", label: "Months" },
  { key: "basis", label: "Basis", cls: "l", fmt: (r) => (r.basis === "steam" ? "Steam" : "Peak") },
  { key: "model", label: "Model", cls: "l", fmt: (r) => r.model ?? "–" },
  { key: "qi", label: "qi", fmt: (r) => fmtInt(r.qi) },
  { key: "di", label: "Di", fmt: (r) => fmtNum(r.di, 3) },
  { key: "r2", label: "R²", fmt: (r) => fmtNum(r.r2) },
  { key: "low", label: "Conf.", cls: "l", fmt: (r) => `<span class="flag ${r.low ? "warn" : "ok"}">${r.low ? "Low" : "High"}</span>` },
  { key: "steam", label: "Steam, m³", fmt: (r) => fmtInt(r.steam) },
  { key: "sor", label: "SOR", fmt: (r) => fmtNum(r.sor) },
  { key: "eur", label: "EUR, m³", fmt: (r) => fmtInt(r.eur) },
  { key: "npv", label: "NPV", fmt: (r) => `<span class="${r.npv < 0 ? "neg" : ""}">${fmtMoney(r.npv)}</span>` },
];
function renderCycles() {
  segmented("cy-battery", batteryOptions(true), state.cy.battery, (v) => { state.cy.battery = v; state.cy.page = 0; renderCycles(); });
  const rows = sortRows(filteredCycles(), state.cy.sort);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  state.cy.page = Math.min(state.cy.page, pages - 1);
  const slice = rows.slice(state.cy.page * PAGE, (state.cy.page + 1) * PAGE);
  $("cy-title").textContent = `${fmtInt(rows.length)} cycles`;
  $("cy-page-info").textContent = `page ${state.cy.page + 1} of ${pages}`;
  $("cy-prev").disabled = state.cy.page === 0;
  $("cy-next").disabled = state.cy.page >= pages - 1;
  renderGrid("cy-table", cycleColumns, slice, state.cy.sort, (s) => { state.cy.sort = s; state.cy.page = 0; renderCycles(); },
    (r) => `class="link" data-id="${r.id}"`);
  $("cy-table").querySelectorAll("tr.link").forEach((tr) => tr.addEventListener("click", () => { location.hash = `#/well/${encodeURIComponent(tr.dataset.id)}`; }));
}
function exportCycles() {
  const rows = sortRows(filteredCycles(), state.cy.sort);
  download("css_cycles.csv", [
    ["uwi", "battery", "cycle", "peak_month", "months", "basis", "model", "qi_m3_month", "di_per_month", "b", "r2", "high_confidence", "steam_m3", "steam_source", "cycle_sor", "eur_m3", "npv_usd", "irr"],
    ...rows.map((r) => [r.id, r.battery, r.n, r.start, r.months, r.basis, r.model, r.qi, r.di, r.b, r.r2, !r.low, r.steam, r.src, r.sor, r.eur, r.npv, r.irr]),
  ]);
}

// ======================================================================
// Screening
// ======================================================================
let screenCache = null;
function screenRows() {
  if (screenCache) return screenCache;
  screenCache = state.batteries.flatMap((b, bi) => b.wells.filter((w) => w.basis === "steam").map((w) => {
    const own = w.fits.filter((f) => f.src === "own" && f.sor != null);
    const priced = w.fits.filter((f) => f.src === "own" && f.hc != null);
    if (!priced.length) return null;
    const last = own[own.length - 1], prior = own[own.length - 2];
    const lastPriced = priced[priced.length - 1];
    const sorChange = prior && prior.sor > 0 ? (100 * (last.sor - prior.sor)) / prior.sor : null;
    const flag = lastPriced.npv < 0 ? "crit" : sorChange != null && sorChange >= 25 ? "warn" : "ok";
    return {
      id: w.id, bi, battery: shortName(b.battery), cycles: own.length, lastSteam: addMonths(last.start, -last.lead), lastSor: last.sor,
      priorSor: prior?.sor ?? null, sorChange, lastNpv: lastPriced.npv, lastNpvCycle: lastPriced.n, steamTotal: w.steamTotal, npv: w.npv,
      flag, flagRank: { crit: 2, warn: 1, ok: 0 }[flag],
    };
  }).filter(Boolean));
  return screenCache;
}
const flagLabel = { crit: "Negative NPV", warn: "SOR rising", ok: "OK" };
const screenColumns = [
  { key: "flagRank", label: "Flag", cls: "l", fmt: (r) => `<span class="flag ${r.flag}">${flagLabel[r.flag]}</span>` },
  { key: "id", label: "UWI", cls: "l", fmt: (r) => `<span class="uwi">${r.id}</span>` },
  { key: "battery", label: "Battery", cls: "l" },
  { key: "cycles", label: "Steam cycles" },
  { key: "lastSteam", label: "Last steam", cls: "l", fmt: (r) => fmtMonth(r.lastSteam) },
  { key: "lastSor", label: "Last SOR", fmt: (r) => fmtNum(r.lastSor) },
  { key: "priorSor", label: "Prior SOR", fmt: (r) => fmtNum(r.priorSor) },
  { key: "sorChange", label: "SOR Δ", fmt: (r) => (r.sorChange == null ? "–" : `${r.sorChange > 0 ? "+" : ""}${r.sorChange.toFixed(0)}%`) },
  { key: "lastNpv", label: "Last priced NPV", fmt: (r) => `<span class="${r.lastNpv < 0 ? "neg" : ""}">${fmtMoney(r.lastNpv)}</span>` },
  { key: "steamTotal", label: "Steam since 2022, m³", fmt: (r) => fmtVol(r.steamTotal) },
  { key: "npv", label: "Well NPV", fmt: (r) => fmtMoney(r.npv) },
];
function renderScreen() {
  segmented("sc-battery", batteryOptions(true), state.sc.battery, (v) => { state.sc.battery = v; renderScreen(); });
  const rows = sortRows(screenRows().filter((r) => state.sc.battery === "all" || r.bi === state.sc.battery), state.sc.sort);
  const count = (f) => rows.filter((r) => r.flag === f).length;
  kpis("sc-kpis", [
    ["Wells screened", fmtInt(rows.length), "own steam, ≥1 priced steam cycle"],
    ["Negative NPV", fmtInt(count("crit")), "latest priced cycle"],
    ["SOR rising ≥25%", fmtInt(count("warn")), "latest vs prior steam cycle"],
    ["OK", fmtInt(count("ok")), "neither flag"],
    ["Median latest SOR", fmtNum(median(rows.map((r) => r.lastSor))), "m³ steam / m³ oil"],
  ]);
  $("sc-count").textContent = `${fmtInt(rows.length)} wells`;
  renderGrid("sc-table", screenColumns, rows, state.sc.sort, (s) => { state.sc.sort = s; renderScreen(); }, (r) => `class="link" data-id="${r.id}"`);
  $("sc-table").querySelectorAll("tr.link").forEach((tr) => tr.addEventListener("click", () => { location.hash = `#/well/${encodeURIComponent(tr.dataset.id)}`; }));
}
function exportScreen() {
  const rows = sortRows(screenRows().filter((r) => state.sc.battery === "all" || r.bi === state.sc.battery), state.sc.sort);
  download("css_resteam_screen.csv", [
    ["flag", "uwi", "battery", "steam_cycles", "last_steam_month", "last_sor", "prior_sor", "sor_change_pct", "last_priced_npv_usd", "steam_since_2022_m3", "well_npv_usd"],
    ...rows.map((r) => [flagLabel[r.flag], r.id, r.battery, r.cycles, r.lastSteam, r.lastSor, r.priorSor, r.sorChange, r.lastNpv, r.steamTotal, r.npv]),
  ]);
}

// ======================================================================
// Home
// ======================================================================
const HOME_WELL = "ABWI106041006604W400"; // three clean steam cycles; any steamed well works

function nextRefresh(built) {
  const [y, m, d] = built.split("-").map(Number);
  const next = new Date(Date.UTC(y, d < 20 ? m - 1 : m, 20));
  return next.toLocaleDateString("en-US", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

// A cycle worth explaining: own Petrinex steam, a trusted fit, and a next steam job to point at.
function figureCycle(well) {
  const fits = well.fits;
  const candidates = fits.filter((f, i) => f.src === "own" && f.model && !f.low && f.sched?.length && fits[i + 1]?.src === "own");
  if (!candidates.length) return null;
  const f = candidates.reduce((a, b) => (b.months > a.months ? b : a));
  return { f, next: fits[fits.indexOf(f) + 1] };
}

function renderHome() {
  const m = state.meta;
  const t = m.totals;
  const [b0, b1] = m.batteries;
  const sheet = [
    ["Petrinex", `${fmtMonth(b0.data_start)} – ${fmtMonth(m.data_end)}`],
    ["AER ST53", `to ${fmtMonth(m.st53_through)}`],
    ["WTI basis", `$${m.headline_wti.value} (${m.headline_wti.as_of})`],
    ["Wells analyzed", fmtInt(t.wells)],
    ["Cycles fitted", fmtInt(t.fitted_cycles)],
    ["High confidence", fmtInt(t.hc_cycles)],
    ["Built", m.built],
    ["Next refresh", nextRefresh(m.built)],
  ];
  $("home-sheet").replaceChildren(...sheet.flatMap(([k, v]) => [el(`<dt>${esc(k)}</dt>`), el(`<dd>${esc(v)}</dd>`)]));

  const f2 = m.first_to_second_all;
  $("home-release").textContent = `Petrinex through ${fmtMonth(m.data_end)}`;
  const findings = [
    `Peak rate fell from a well's 1st to its 2nd high-confidence cycle in <b>${fmtPct(f2.qi_down_pct)}</b> of ${fmtInt(f2.wells)} wells, and oil recovered per cycle in <b>${fmtPct(f2.eur_down_pct)}</b>.`,
    `Only <b>${fmtInt(b0.stats.steamed_wells)} of ${fmtInt(b0.stats.wells)}</b> ${esc(shortName(b0.name))} producers take steam through their own wellbore, against <b>${fmtInt(b1.stats.steamed_wells)} of ${fmtInt(b1.stats.wells)}</b> at ${esc(shortName(b1.name))}.`,
    `Median steam-oil ratio of a steam-anchored cycle: <b>${fmtNum(b0.stats.median_cycle_sor)}</b> at ${esc(shortName(b0.name))}, <b>${fmtNum(b1.stats.median_cycle_sor)}</b> at ${esc(shortName(b1.name))}.`,
    `<b>${fmtPct(t.cycles_negative_pct, 1)}</b> of priced cycles fail to pay back their steam; modelled NPV across all of them is <b>${fmtMoney(t.npv)}</b>.`,
    `<b>${fmtPct(t.low_confidence_pct)}</b> of fitted cycles are too short or too irregular to trust and are left unpriced.`,
  ];
  $("home-findings").replaceChildren(...findings.map((h) => el(`<li>${h}</li>`)));

  const sources = [
    ["Petrinex public data", "Monthly oil, hours on and steam injection for every well", fmtMonth(m.data_end)],
    ["AER ST53", "Steam and bitumen for the Cold Lake scheme (approval 8558)", fmtMonth(m.st53_through)],
    ["EIA", "WTI spot price used for the stored economics", m.headline_wti.as_of],
    ["EIA", "Latest WTI quote, for the what-if panel", m.latest_wti.as_of],
  ];
  $("home-sources").replaceChildren(...sources.map((r) => el(`<tr><td>${esc(r[0])}</td><td>${esc(r[1])}</td><td class="num">${esc(r[2])}</td></tr>`)));

  renderTicker();
  renderHomeFigure();
}

// Ticker: latest WTI against the prior EIA close, then each battery's latest month against the month before.
function tickerItem(sym, value, prev, { unit = "", digits = 2, note = "" } = {}) {
  const fmt = (v) => v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  let change = `<span class="tk-c flat">no change</span>`;
  if (prev != null && prev !== 0) {
    const d = value - prev, pct = (100 * d) / Math.abs(prev);
    const dir = Math.abs(pct) < 0.005 ? "flat" : d > 0 ? "up" : "down";
    const arrow = dir === "up" ? "\u25B2" : dir === "down" ? "\u25BC" : "\u25A0";
    const sign = pct >= 0 ? "+" : "\u2212";
    change = `<span class="tk-c ${dir}">${arrow} ${fmt(Math.abs(d))} (${sign}${Math.abs(pct).toFixed(2)}%)</span>`;
  }
  return `<span class="tk"><span class="tk-sym">${esc(sym)}</span><span class="tk-v">${esc(unit)}${fmt(value)}</span>${change}${note ? `<span class="tk-n">${esc(note)}</span>` : ""}</span>`;
}

function renderTicker() {
  const m = state.meta;
  const items = [];
  const hist = m.latest_wti.history || [];
  const [prevDay, lastDay] = hist.length >= 2 ? hist.slice(-2) : [null, [m.latest_wti.as_of, m.latest_wti.value]];
  const day = (d) => new Date(`${d}T00:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
  const diff = m.assumptions.wcs_differential.value;
  items.push(tickerItem("WTI", lastDay[1], prevDay?.[1], { unit: "$", note: `EIA ${day(lastDay[0])}` }));
  items.push(tickerItem("WCS est.", lastDay[1] - diff, prevDay ? prevDay[1] - diff : null, { unit: "$", note: `WTI less $${diff}` }));
  if (hist.length >= 6) {
    const ref = hist[hist.length - 6];
    items.push(tickerItem("WTI 5-day", lastDay[1], ref[1], { unit: "$", note: `vs ${day(ref[0])}` }));
  }
  const days = (r) => { const [y, mo] = r.m.split("-").map(Number); return new Date(Date.UTC(y, mo, 0)).getUTCDate(); };
  state.batteries.forEach((b) => {
    const rows = b.monthly.filter((r) => r.oil > 0);
    const [p, c] = rows.slice(-2);
    if (!p || !c) return;
    const name = shortName(b.battery).toUpperCase();
    const when = fmtMonth(c.m);
    items.push(tickerItem(`${name} OIL`, c.oil / days(c), p.oil / days(p), { digits: 0, note: `m\u00B3/d, ${when}` }));
    if (c.steam || p.steam) items.push(tickerItem(`${name} STEAM`, c.steam / days(c), p.steam / days(p), { digits: 0, note: `m\u00B3/d, ${when}` }));
    items.push(tickerItem(`${name} WELLS`, c.wells, p.wells, { digits: 0, note: `producing, ${when}` }));
  });
  const sor = state.batteries[0].monthly.filter((r) => r.schemeSor != null);
  if (sor.length >= 2) {
    const [p, c] = sor.slice(-2);
    items.push(tickerItem("ST53 SOR", c.schemeSor, p.schemeSor, { note: `Cold Lake scheme, ${fmtMonth(c.m)}` }));
  }
  const track = $("ticker-track");
  const run = items.join("");
  track.innerHTML = `<div class="ticker-run">${run}</div><div class="ticker-run" aria-hidden="true">${run}</div>`;
  const width = track.firstElementChild.scrollWidth;
  track.style.setProperty("--ticker-duration", `${Math.max(30, Math.round(width / 45))}s`);
}

function renderHomeFigure() {
  const entry = state.wells.get(HOME_WELL) || [...state.wells.values()].find(({ well }) => figureCycle(well));
  const pick = entry && figureCycle(entry.well);
  if (!pick) { $("view-home").querySelector(".fig").hidden = true; return; }
  const { well } = entry, { f, next } = pick;
  const battery = state.batteries[entry.b];
  const idx = (ym) => { const [y, mo] = ym.split("-").map(Number); const [y0, m0] = well.start.split("-").map(Number); return (y - y0) * 12 + (mo - m0); };
  const steamStart = addMonths(f.start, -f.lead);
  const lastOffset = Math.max(...f.sched.map(([o]) => o));
  const steamEnd = addMonths(steamStart, lastOffset);
  const peakOffset = f.sched.reduce((a, b) => (b[1] > a[1] ? b : a))[0];
  const nextStart = addMonths(next.start, -next.lead);
  const x = well.oil.map((_, k) => iso(addMonths(well.start, k)));

  const traces = [
    { x, y: well.oil, type: "scatter", mode: "lines+markers", line: { color: css("--raw"), width: 1 }, marker: { size: 4, color: css("--raw") },
      hovertemplate: "%{x|%b %Y}: %{y:,.0f} m³ oil<extra></extra>" },
    { x, y: well.steamM, type: "bar", yaxis: "y2", marker: { color: css("--series-3") }, hovertemplate: "%{x|%b %Y}: %{y:,.0f} m³ steam<extra></extra>" },
  ];
  for (const c of well.fits.filter((c) => c.model)) {
    const ts = Array.from({ length: c.months }, (_, i) => i);
    traces.push({ x: ts.map((i) => iso(addMonths(c.start, i))), y: ts.map((i) => predict(i, c.model, c.qi, c.di, c.b)), type: "scatter", mode: "lines",
      line: { color: c === f ? css("--good") : css("--ink-3"), width: c === f ? 2.5 : 1.5 }, hovertemplate: `Cycle ${c.n} fit: %{y:,.0f} m³<extra></extra>` });
  }
  const band = (a, b, fill) => ({ type: "rect", xref: "x", yref: "paper", x0: iso(a), x1: iso(b), y0: 0, y1: 1, fillcolor: fill, opacity: 0.09, line: { width: 0 }, layer: "below" });
  const shapes = [
    band(steamStart, addMonths(steamEnd, 1), css("--series-3")),
    band(addMonths(steamEnd, 1), f.start, css("--ink-3")),
    band(f.start, addMonths(f.start, f.months), css("--good")),
  ];
  const callout = (n, at, y, yref, ay = -30) => ({ x: iso(at), y, xref: "x", yref, text: `<b>${n}</b>`, showarrow: true, arrowhead: 0, arrowwidth: 1,
    arrowcolor: css("--ink-2"), ax: 0, ay, bgcolor: css("--surface"), bordercolor: css("--ink"), borderwidth: 1, borderpad: 3,
    font: { family: css("--mono"), size: 11, color: css("--ink") } });
  const steamAt = (ym) => well.steamM[idx(ym)] ?? 0;
  const oilAt = (ym) => well.oil[idx(ym)] ?? 0;
  const soakMid = addMonths(steamEnd, Math.max(1, Math.round(idx(f.start) - idx(steamEnd)) >> 1));
  const annotations = [
    callout(1, addMonths(steamStart, peakOffset), steamAt(addMonths(steamStart, peakOffset)), "y2"),
    callout(2, soakMid, oilAt(soakMid), "y"),
    callout(3, f.start, f.qi, "y", -24),
    callout(4, addMonths(f.start, Math.floor(f.months / 2)), predict(Math.floor(f.months / 2), f.model, f.qi, f.di, f.b), "y"),
    callout(5, nextStart, steamAt(nextStart), "y2"),
    ...[["Oil, m³/month", 1], ["Steam, m³", 0.27]].map(([text, y]) => ({ x: 0, xref: "paper", y, yref: "paper", xanchor: "left", yanchor: "top", text, showarrow: false, font: { size: 10, color: css("--ink-3") } })),
  ];
  const ax = { gridcolor: css("--grid"), linecolor: css("--axis"), zerolinecolor: css("--axis"), rangemode: "tozero", tickformat: "~s" };
  plot("home-fig", traces, baseLayout({ shapes, annotations, hovermode: "closest", bargap: 0.25, margin: { l: 50, r: 14, t: 26, b: 28 },
    yaxis: { ...ax, domain: [0.36, 1] }, yaxis2: { ...ax, domain: [0, 0.27] } }));

  $("home-fig-well").innerHTML = `<a href="#/well/${encodeURIComponent(well.id)}">${esc(well.id)}</a> · ${esc(battery.battery)}`;
  const items = [
    ["Steam", `${fmtInt(f.steam)} m³ injected over ${lastOffset + 1} months from ${fmtMonth(steamStart)}.`],
    ["Soak and ramp-up", `The well heats and comes back on; ${f.lead} months from first steam to peak.`],
    ["Peak", `${fmtInt(f.qi)} m³/month in ${fmtMonth(f.start)}. The cycle's decline is fitted from here.`],
    ["Decline", `${f.model[0].toUpperCase()}${f.model.slice(1)} fit, R² ${fmtNum(f.r2)}: ${fmtInt(f.eur)} m³ over ${f.months} months for a steam-oil ratio of ${fmtNum(f.sor)}.`],
    ["Re-steam", `Next steam job from ${fmtMonth(nextStart)} starts cycle ${next.n}.`],
  ];
  $("home-callouts").replaceChildren(...items.map(([k, v], i) => el(`<li><span class="co-n">${i + 1}</span><b>${esc(k)}.</b> ${esc(v)}</li>`)));
  $("home-fig-note").textContent = `Each steam job is its own cycle with its own decline and economics. This one cost ${fmtMoney(f.steam * steamCostPerM3(baseAssumptions()))} in steam and returned an NPV of ${fmtMoney(f.npv)}. Thin grey lines are the well's other fitted cycles.`;
}

function lookupWell(e) {
  e.preventDefault();
  const q = $("home-uwi").value.trim().toUpperCase().replace(/[\s\/-]/g, "");
  if (!q) return;
  const ids = [...state.wells.keys()];
  const hit = ids.find((id) => id === q) || ids.find((id) => id.includes(q));
  if (hit) location.hash = `#/well/${encodeURIComponent(hit)}`;
  else $("home-lookup-msg").textContent = `No analyzed well matches “${$("home-uwi").value.trim()}”.`;
}

// ======================================================================
// Routing + shell
// ======================================================================
function route() {
  const hash = location.hash || "#/home";
  const legacy = hash.match(/^#well=([^&]+)/);
  if (legacy) { location.replace(`#/well/${legacy[1]}`); return; }
  const [, view = "home", arg] = hash.match(/^#\/([^/]+)\/?(.*)$/) || [];
  state.view = ["home", "overview", "well", "cycles", "screen", "method"].includes(view) ? view : "home";
  if (state.view === "well" && arg) {
    const id = decodeURIComponent(arg);
    const entry = state.wells.get(id);
    if (entry) { state.wl.id = id; state.wl.battery = entry.b; }
  }
  document.querySelectorAll(".rail a").forEach((a) => a.setAttribute("aria-current", a.dataset.view === state.view ? "page" : "false"));
  document.querySelectorAll(".view").forEach((v) => (v.hidden = v.id !== `view-${state.view}`));
  render();
}
function render() {
  if (state.view === "home") renderHome();
  if (state.view === "overview") renderOverview();
  if (state.view === "well") { renderWellBrowser(); renderWellPane(); }
  if (state.view === "cycles") renderCycles();
  if (state.view === "screen") renderScreen();
}

function renderShell() {
  const m = state.meta;
  $("vintage").textContent = `Petrinex through ${fmtMonth(m.data_end)}`;
  $("st-data").textContent = `Petrinex ${fmtMonth(m.batteries[0].data_start)}–${fmtMonth(m.data_end)}`;
  $("st-st53").textContent = `ST53 through ${fmtMonth(m.st53_through)}`;
  $("st-wti").textContent = `WTI $${m.headline_wti.value} (EIA ${m.headline_wti.as_of}) · gas $${m.assumptions.gas_price_usd_per_gj.value}/GJ`;
  $("st-build").textContent = `built ${m.built}`;
}

async function main() {
  const meta = await (await fetch("data/meta.json")).json();
  state.meta = meta;
  state.batteries = await Promise.all(meta.batteries.map(async (b) => (await fetch(`data/${b.file}`)).json()));
  state.batteries.forEach((b, bi) => b.wells.forEach((w) => state.wells.set(w.id, { well: w, b: bi })));
  renderShell();
  $("home-uwi-list").replaceChildren(...[...state.wells.keys()].sort().map((id) => el(`<option value="${id}">`)));
  $("home-lookup").addEventListener("submit", lookupWell);
  $("home-uwi").addEventListener("input", () => { $("home-lookup-msg").textContent = ""; });

  $("wl-search").addEventListener("input", (e) => { state.wl.query = e.target.value; renderWellBrowser(); });
  $("wl-sort").addEventListener("change", (e) => { state.wl.sort = e.target.value; renderWellBrowser(); });
  $("wl-steamed").addEventListener("change", (e) => { state.wl.steamed = e.target.checked; renderWellBrowser(); });
  $("wl-multi").addEventListener("change", (e) => { state.wl.multi = e.target.checked; renderWellBrowser(); });
  $("cy-basis").addEventListener("change", (e) => { state.cy.basis = e.target.value; state.cy.page = 0; renderCycles(); });
  $("cy-conf").addEventListener("change", (e) => { state.cy.conf = e.target.value; state.cy.page = 0; renderCycles(); });
  $("cy-prev").addEventListener("click", () => { state.cy.page--; renderCycles(); });
  $("cy-next").addEventListener("click", () => { state.cy.page++; renderCycles(); });
  $("cy-export").addEventListener("click", exportCycles);
  $("sc-export").addEventListener("click", exportScreen);
  $("theme-toggle").addEventListener("click", () => {
    const dark = getComputedStyle(document.documentElement).colorScheme.includes("dark");
    document.documentElement.dataset.theme = dark ? "light" : "dark";
    localStorage.setItem("theme", document.documentElement.dataset.theme);
    render();
  });
  window.addEventListener("hashchange", route);
  route();
}

if (window.Plotly) main();
else window.addEventListener("load", main, { once: true });
