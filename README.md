# SteamCycle

Per-cycle decline, steam and economics analytics for two Cold Lake cyclic steam stimulation (CSS) batteries, built on public Alberta data: Petrinex monthly volumes (oil, hours on, steam injected per well), the AER's ST53 in-situ scheme report, and the EIA's WTI price. The data refreshes itself every month.

- **Web app**: [steamcycle.pages.dev](https://steamcycle.pages.dev/): home page, asset overview, well analysis, cycle register, re-steam screening, CSV exports. Static (no server), so it reprices every cycle in the browser.
- **Power BI report**: [petro-decline-curve.pbix](https://github.com/jasonou216/Petro-decline-curve/blob/main/powerbi/petro-decline-curve.pbix)

## Preview

![Figure 1: Home](screenshots/home.png)
*Home: a ticker of the latest WTI close (green up, red down, against the prior EIA close) and each battery's latest month against the one before, a well lookup, the current release sheet, a worked example of one real steam cycle with numbered callouts, and this release's headline findings, all read from the latest build.*

![Figure 2: Asset overview](screenshots/asset_overview.png)
*Asset overview: headline KPIs, monthly oil and steam by battery, each battery's steam-oil ratio against the ST53 scheme ratio, and median peak rate and recovery by cycle position.*

![Figure 3: Well production and steam](screenshots/well_production_steam.png)
*Well analysis: monthly oil with the fitted Arps curve per cycle (green = high confidence, amber = low), the well's own Petrinex steam injections, and uptime from Petrinex hours (grey bands = plant outage or downtime months).*

![Figure 4: Cycle economics](screenshots/well_economics.png)
*Cycle economics: WTI, discount-rate, gas-price and opex sliders reprice every cycle live. Each cycle shows its steam, steam-to-peak lead, cycle steam-oil ratio (SOR), EUR, steam cost, NPV, IRR and payback, then compares the well with the battery median at each cycle position.*

![Figure 5: Cycle register](screenshots/cycle_register.png)
*Cycle register: every fitted cycle in one sortable, filterable table (battery, steam-anchored or peak-detected, confidence), exportable to CSV.*

![Figure 6: Re-steam screening](screenshots/resteam_screening.png)
*Re-steam screening: steamed wells flagged on their latest priced cycle: red if it didn't pay back its steam, amber if it needed 25%+ more steam per m3 of oil than the cycle before.*

## Why this isn't a standard decline curve project

Cold Lake bitumen is too thick to flow on its own (about 100,000 cP at 13 C), so operators use Cyclic Steam Stimulation (CSS): inject steam for 4-6 weeks, soak, produce until the rate falls off, re-steam, repeat. Imperial's filings with the AER put a well's life at 8-17 cycles over up to 50 years, with production periods stretching from a few months early on to years late in life. That rules out the usual decline-curve approaches:

1. **Well-level continuous decline** doesn't work: wells cycle in a sawtooth, not a smooth decline.
2. **Pad-level aggregation** doesn't work either. Mahihkan is a flat, managed plateau; Nabiye's apparent rise was new wells coming online, not existing wells improving.
3. **Per-cycle analysis** does: find each decline segment after a production peak per well, fit a decline curve to each on its own.

## Batteries analyzed

| Battery | Operator | Wells | HC cycles | Avg. HC cycles/well | EUR (m3) | NPV | Wells w/ negative NPV | Cycles w/ negative NPV |
|---|---|---|---|---|---|---|---|---|
| Mahihkan Battery 02-21 | Imperial Oil | 1,467 | 1,362 | 0.93 | 3,800,875 | $1,130,773,825 | 0.9% (of 851) | 0.6% |
| Nabiye 11-23 | Imperial Oil | 260 | 137 | 0.53 | 622,532 | $177,135,122 | 0.0% (of 120) | 0.7% |

Combined (Petrinex through Oct 2026): 72.5% of fitted cycles are low confidence, 0.6% of high-confidence cycles are negative NPV, total modelled NPV $1,307,908,947 at WTI $86.72 (EIA, 1 Dec 2026), mean $873k and median $456k **per cycle**. The exact assumptions the stored NPVs were run at are in [`notebooks/output/economics_run.json`](notebooks/output/economics_run.json). **"Modelled NPV" is not an asset valuation**, see Key findings and Limitations. EUR is in m3 (Petrinex's unit). "Avg. HC cycles/well" is out of every analyzed well, including the half with zero or one.

Not analyzed: 21 continuous-process wells (see Methodology), 13 wells with under six months of history, and 115 wells that never top 50 m3/month. Battery volumes match the rates Imperial reported to the AER within 0-5% for 2023-24 (`notebooks/output/filings_validation.txt`).

## Theory

**Arps decline**: `q(t) = qi / (1 + b*Di*t)^(1/b)`, fit per cycle in three forms (exponential b=0, harmonic b=1, hyperbolic general form), on producing months only (shut-in and plant-outage months excluded). Winner picked **by AICc, not R2**: hyperbolic's extra parameter almost always wins on raw R2 regardless of merit; AICc corrects for that even at small sample sizes. Each form needs at least 2 residual degrees of freedom to be attempted.

**EUR**: `EUR = sum(t=0..T-1) q(t)`, where T is the cycle's observed duration, not an economic limit. Summed on the same monthly grid NPV uses, so the two are always consistent.

**NPV**: `NPV = sum(t) [q_t * (price - opex) - steam_t * steam_cost_per_m3] / (1+r)^t`, monthly from the first month of steam. Price is WCS (WTI minus differential): a single day's live EIA spot quote held flat for the whole projection, not a forward strip, with a `config.yaml` fallback. Steam is paid in the months it was actually injected, at `fuel (2.8 GJ/m3) x gas price ($2.00/GJ) + $2/m3 non-fuel = $7.60/m3`; production starts at the cycle's observed steam-to-peak lead.

## Methodology notes

- **Which wells**: each producer is profiled first (`wells.py`). Left out: wells with under 6 months of history, wells under 50 m3/month, and 21 Nabiye wells running 3,500-7,500 m3/month with no shut-in since mid-2024, which is how an SA-SAGD pad behaves, not a CSS well (SAGD produces continuously, no steam cycles). Sidetracks (well ID event suffix not 00) and wells that started inside the window are flagged, not excluded.
- **Steam (Petrinex)**: steam injection is reported per well at the injection facilities (`ActivityID=INJ`, `ProductID=STEAM`). Months of steam at most one month apart form one steam episode. A well with its own steam gets **steam-anchored cycles**: each episode starts a cycle, the cycle's decline starts at the oil peak within six months of the episode ending, and it ends the month before the next episode. That cycle carries its real steam volume and monthly schedule into the economics.
- **Steam (AER ST53)**: wells with no steam through their own wellbore (most of Mahihkan, see Key findings) keep peak-detected cycles and are charged the Imperial Cold Lake scheme's trailing-12-month steam-oil ratio from ST53 (approval 8558) times the oil the cycle produced, labelled `st53_sor_allocation` everywhere it appears.
- **Hours on (downtime)**: Petrinex's `Hours` field is kept. For wells with steam, a month under 50% uptime with no steam within two months is downtime (shut-in for part of the month, not decline): interpolated for detection and dropped from fits, like plant outages. 2,211 well-months are flagged.
- **Cycle detection (no own steam)**: peak detection with relative/local prominence (a peak must clear its own preceding trough, not the well's all-time max), 4-month minimum spacing, startup ramp excluded. The 40% prominence threshold was checked, not assumed: 25 rejected near-miss candidates (30-40% band) judged by eye, ~60% were confirmed noise.
- **Plant outages**: a shutdown cuts every well at once and the recovery looks like a wave of re-steams (Nabiye had 67 cycle starts in Nov 2023 against a monthly median of 27 before masking). Months where a battery runs under 80% of its rolling baseline are interpolated for detection and dropped from fits. The detector finds Nabiye's documented Aug-Sep 2023 shutdown and the slow recovery after it.
- **Confidence flagging**: low confidence if the cycle is too short, R2 is poor, a parameter hits its bound, or too few producing months remain. About 72% are flagged, and the share barely moves when cycles are cut differently (see below), so it comes from the shape of the data: late-life production within a cycle often rises then falls, and Arps curves only decline. Excluded from EUR/NPV totals.
- **Shut-in months are excluded from fitting, not from EUR/NPV.** The curve fits producing months only, but still projects across the cycle's full duration, so a real mid-cycle interruption gets modeled revenue it didn't earn. Deliberate choice.

## Key findings

- **Recovery drops cycle-over-cycle.** From a well's 1st to its 2nd high-confidence cycle, qi falls in 69% of 401 wells and per-cycle recovery in 59% (Mahihkan 69% / 59%, Nabiye 73% / 47% of only 15 wells). The direction held in all five peak-detection settings tried (qi 59-83%, recovery 44-86%) and with sidetracks excluded (69% / 59%), but the size depends on how cycles are cut (`notebooks/output/sensitivity_report.txt`). Imperial's filings say the same thing for CSS in general: more steam each cycle to repressurize, wells communicating, more heat lost to the overburden.
- **"Cycle 1" is the first cycle in the data, not the first of the well's life.** Mahihkan has produced since 1985, so most cycles here are mid or late life. Only wells that started inside the window have lifetime numbers, and just 7 of them have a 1st-to-2nd transition, too few to say anything.
- **Most Mahihkan producers are not steamed through their own wellbore.** Only 248 of 1,279 fittable Mahihkan wells show steam in Petrinex in 2022-2026, while 94 dedicated injectors take steam and never produce: in this window Mahihkan behaves more like a steamflood driven by neighbouring injectors than well-by-well CSS. Nabiye is classic CSS: 259 of 259 wells are steamed directly. The battery's own steam/oil ratio (1.0-1.7 at Mahihkan) sits well below the scheme's ST53 SOR (4.0-4.7) because steam into neighbouring injectors isn't counted against it, which is why those wells are charged the scheme SOR instead.
- **Steam cycles are real but often short.** Steam-anchored cycles have a median steam-start-to-peak lead of 5-7 months and a median cycle SOR of 5.75 (Mahihkan) and 8.47 (Nabiye). About 80% of them are low confidence, mostly too few producing months to fit before the next steam job, which is an honest result of anchoring cycles to real steam rather than to every production hump.
- **SA-SAGD wells were driving the totals, and are now out.** In an earlier run those 21 wells were 7 of the 12 highest-NPV wells and a third of Nabiye's NPV. Imperial's 2025 filing says its first commercial SA-SAGD pad (S01, Grand Rapids) started producing at Nabiye in 2024, and the 21 wells' 2024 volume (662k m3) is within 13% of the 584k m3 reported for that pad. The filings list no well IDs, so the match is inferred from timing, rate and location. With them gone the top 10 wells are 8.4% of NPV.
- **NPV/EUR totals are a scale illustration, not the headline.** Real barrels under illustrative cost assumptions.
- **Tying steam cost to real steam volumes removed most of the "negative NPV" result.** The old flat $200k per cycle (about $26/m3) scored 17% of cycles negative. Charging each cycle's actual or ST53-allocated steam at $7.60/m3 gives 0.6%; the median Petrinex-steamed cycle uses 23,000 m3 and costs $175k, the median allocated cycle $44k. The result is now driven by the gas price: 0.5% negative at $1/GJ, 1.3% at $6/GJ (`economics_full_report.txt`, section 5). Carbon pricing on steam-generation emissions isn't included and would raise it.

## Limitations

- Petrinex's Files API 404s before 2022-01. The filings put first production at Mahihkan in 1985 and Nabiye in 2015, and older data may exist through other Petrinex/AER channels (their catalogue references data back to 2002), not pursued here.
- **Cycles on wells without their own steam are still decline segments after a production peak, not confirmed steam jobs** (4,404 of 5,450 fittable cycles, all at Mahihkan). Their steam is an allocation at the scheme SOR, not a measurement. Steam-anchored cycles (1,046) are tied to real injection.
- **ST53 is scheme-wide.** The Cold Lake scheme (approval 8558) covers all of Imperial's Cold Lake plants, so its SOR is an average across them, not these two batteries.
- **Not modelled:** LASER diluent co-injection (about 19 Mahihkan pads per the filings, which Imperial says can add more than 5% of effective bitumen in place on late cycles) and infill wells. There's no well-to-pad mapping to flag them. LASER should lift later cycles, which would hide part of the decline rather than create it.
- **Sidetracks** (46 wells, 3%) have a first-cycle EUR about 2.7x other wells'. Flagged, left in; excluding them doesn't change the main finding.
- **Reporting change at Mahihkan:** 184 wells first appear in May 2026, the month the battery's well count jumps by about 190 and its rate by 16%. It looks like a facility change rather than drilling (the filings report a handful of drilled or redrilled wells a year), but I can't confirm it from the data.
- **Outage detection is data-driven.** The 2022-operating-year filing wasn't available, so only Nabiye's 2023 shutdown is corroborated; it also flags Nabiye in May 2026 and Mahihkan in Feb 2022.
- Revenue is priced at the WCS blended rate against raw bitumen volume with only a flat differential; a real bitumen netback nets out diluent (condensate, ~25-30% of WCS) separately, so netback here is optimistic.
- **No Crown royalty or abandonment/reclamation liability.** Alberta oil sands royalty is ~1-9% of gross pre-payout, 25-40% of net post-payout. Not modeled at all, materially overstates every NPV figure.
- Economics are per cycle; shared pad and plant costs (water treatment, steam-generator capital, carbon pricing) aren't allocated. The steam cost is fuel plus a flat non-fuel charge per m3 at an illustrative AECO gas price.
- All monetary figures are USD. Alberta opex is normally quoted CAD; no conversion applied. The 10% discount rate is nominal but applied to flat, non-escalating cash flows, which understates true NPV.
- The R2 >= 0.5 "high confidence" threshold is a starting guess, not validated. Tightening to 0.7 keeps 67% of cycles and 69% of NPV, so the totals don't lean on the low-R2 band.
- The two batteries are a hardcoded constant (`TARGET_BATTERIES` in `data.py`), not a runtime parameter. Built for CSS thermal specifically, wouldn't hold for conventional or SAGD without adaptation.
- IRR can hit meaningless thousands-of-percent values for a tiny/front-loaded cost basis; NPV is the reliable number. IRR is also undefined (not a bug) when a cash flow never goes negative, shown as "n/a (never negative)".
- Production is the instantaneous monthly rate (no mid-month convention). Curve fitting is unweighted, so early high-rate months dominate more than the tail, which is what EUR and late-cycle economics hinge on.

## Sources

Petrinex Alberta public volumetric data (monthly Vol CSVs, 2022-01 onward). AER ST53, Alberta In Situ Oil Sands Production Summary (monthly, scheme 8558). EIA WTI spot (RWTC).

Imperial Oil, Cold Lake Operations, Directive 054 Annual Submission to the AER (approval 8558): 2021 operating year (June 2022), 2023 (June 2024), 2024 (June 2025). Used for cycle and steam timing, plant bitumen rates, and the SA-SAGD, LASER, infill and outage context above. The 2022-operating-year submission wasn't available.

## Files

- [`site/`](site/): the SteamCycle web app (plain HTML/JS and Plotly, no build step), hosted on Cloudflare Pages; `site/econ.js` re-implements the NPV model and `site/econ.test.mjs` checks it against the Python output to the cent
- [`src/petro_decline/data.py`](src/petro_decline/data.py): Petrinex pull (oil, Hours, steam injection), filtering, injector ID
- [`src/petro_decline/steam.py`](src/petro_decline/steam.py): steam episodes, schedules, ST53 reader
- [`src/petro_decline/downtime.py`](src/petro_decline/downtime.py): partial-month shut-ins from Petrinex Hours
- [`src/petro_decline/wells.py`](src/petro_decline/wells.py): per-well profile, eligibility and sidetrack/new-well flags
- [`src/petro_decline/outages.py`](src/petro_decline/outages.py): plant-outage months
- [`src/petro_decline/cycles.py`](src/petro_decline/cycles.py): cycle detection
- [`src/petro_decline/decline.py`](src/petro_decline/decline.py): Arps fitting, model selection
- [`src/petro_decline/eur.py`](src/petro_decline/eur.py): EUR
- [`src/petro_decline/economics.py`](src/petro_decline/economics.py): NPV, IRR, live WTI
- [`config.yaml`](config.yaml): sourced economic assumptions
- [`tests/`](tests/): unit tests, one file per `src/petro_decline/` module
- [`notebooks/detect_cycles_full.py`](notebooks/detect_cycles_full.py): full-scale cycle detection (feeds `decline.py`)
- [`notebooks/steam_attribution_full.py`](notebooks/steam_attribution_full.py): steam per cycle (Petrinex or ST53 allocation) and the battery-vs-scheme SOR check
- [`scripts/run_pipeline.sh`](scripts/run_pipeline.sh): the whole refresh, end to end; [`scripts/build_site.py`](scripts/build_site.py) exports `site/data/`
- [`.github/workflows/refresh-data.yml`](.github/workflows/refresh-data.yml): monthly full refresh and a weekday WTI update, committed back to `main`
- [`notebooks/sensitivity_checks.py`](notebooks/sensitivity_checks.py): reruns detection under other settings, splits the main finding by well group
- [`notebooks/validate_against_filings.py`](notebooks/validate_against_filings.py): Petrinex volumes vs. Imperial's AER-reported rates
- `data/processed/`, `notebooks/output/`: pipeline outputs, committed so a refresh doesn't have to re-pull every month
- [`src/petro_decline/bi_export.py`](src/petro_decline/bi_export.py): star-schema CSV export (`bi_exports/`) for the Power BI companion report below

## Architecture

Pipeline diagram (data sources through to the web app and the Power BI export) is in [`docs/architecture.md`](docs/architecture.md).

## Automatic refresh

A GitHub Action runs on the 20th of every month: it pulls any newly published Petrinex months (re-pulling the last three, which operators amend), fetches the latest ST53, reruns detection, fits, steam attribution and economics at that day's WTI, runs the Python and JavaScript tests, and commits the new outputs. Cloudflare Pages redeploys the site from that commit. A lighter run every weekday refreshes only the WTI price history behind the home page ticker and the "Use latest WTI" button, and commits only if EIA has published a new price. To run it locally: `bash scripts/run_pipeline.sh` (or `--skip-pull` to reuse the data already downloaded).

## Power BI companion report

A second, separate look at the same data: [`powerbi/petro-decline-curve.pbix`](powerbi/petro-decline-curve.pbix), built in Power BI Desktop against the star schema in `bi_exports/` (`dim_battery`, `dim_well`, `fact_cycle`, `fact_well_month`). DAX measure definitions are in [`docs/power_bi_measures.md`](docs/power_bi_measures.md). Requires Power BI Desktop (free, Windows) to open.

## How to run

```bash
git clone https://github.com/jasonou216/Petro-decline-curve.git
cd Petro-decline-curve
python -m venv .venv
.venv\Scripts\activate       # Windows
source .venv/bin/activate    # Mac/Linux
pip install -r requirements.txt
pip install -e .
# add a .env file with EIA_API_KEY=your-key-here (free at eia.gov/opendata)
# without it, economics falls back to config.yaml's dated price

python -m http.server 8600 --directory site   # open http://localhost:8600
bash scripts/run_pipeline.sh --skip-pull       # rerun the analysis on the committed data
bash scripts/run_pipeline.sh                   # pull new Petrinex/ST53 data first
pytest && node --test site/                    # Python tests, then browser-vs-Python NPV check
```

## Tools

Python, pandas, numpy, scipy, PyYAML, python-dotenv, JavaScript, Plotly.js, Petrinex public API, AER ST53, EIA public API, GitHub Actions, Cloudflare Pages, Power BI (Power Query, DAX).

## Data license

Petrinex data is Government of Alberta Crown copyright, acknowledged here. Used for non-commercial purposes per [Petrinex's terms of use](https://www.petrinex.ca/terms), which permit that without separate consent.

## Skills demonstrated

Time-series analysis • signal processing (peak detection) • nonlinear curve fitting • statistical model selection (AICc) • financial modeling (NPV, IRR, sensitivity analysis) • steam/SOR attribution • API integration • automated data pipelines (CI) • web application development • BI modelling (star schema, DAX) • unit testing • domain-specific problem framing (petroleum engineering)

## How this was built

Claude (Anthropic) was used throughout as a coding assistant, implementation, debugging, and structured code review (see `KNOWN_ISSUES.md`). Every methodology call was mine: per-cycle vs. pad-level fitting, AIC-then-AICc model selection, what EUR/NPV should and shouldn't claim, which cost assumptions to flag as illustrative rather than real. Each was checked against the raw data before I accepted it.
