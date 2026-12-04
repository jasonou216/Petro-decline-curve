# Known issues

Notes from going back over this project critically after the first version was working: what I caught and fixed, and what I'm leaving as a known limitation instead of pretending it's not there.

## Fixed

| # | Issue | Fix |
|---|---|---|
| 1 | `eur.cycle_eur` (continuous integral) and `economics.cycle_cash_flows` (discrete monthly sum) built NPV/EUR from different volumes for the same cycle | `cycle_eur` now sums the identical monthly grid `cycle_cash_flows` uses |
| 2 | With n=3 points, hyperbolic's 3 params had zero residual DOF, forcing a near-perfect fit and a structurally-winning AIC regardless of merit | Switched to AICc, require `n >= k+2` per model before it's attempted |
| 3 | `well_oil_series` zero-fills shut-in months, and those zeros were fit as real production, distorting qi/Di | Fit uses producing months only; EUR/NPV still span the full cycle duration |
| 4 | Glossary said harmonic "flattens more than either other shape" (false once b>1 hyperbolic is allowed); EUR and Confidence entries were stale | Reworded |
| 5 | IRR could display a meaningless 5-6 digit percentage; `(n/a)` didn't say whether cash flow was never negative or never profitable | Capped at ">500%, not meaningful"; n/a now says which |
| 6 | Hardcoded counts in two notebook scripts went stale after re-fits; `economics_full_report.txt` contradicted its own table | Report header is an f-string off `len(econ)`; docstrings no longer hardcode counts |
| 7 | `DEVNOTES.md` claimed full test coverage; only a smoke test existed | Real tests for every module in `src/petro_decline/` |
| 8 | README said the 581 single-cycle wells were "mostly Nabiye" (backwards, 88% Mahihkan); NPV mean/median had no unit; "live EIA price" implied more than a flat single-day quote; near-miss review wording read as 60% of *accepted* cycles | Corrected in the README |
| 9 | `well_oil_series` filtered `OIL` only while `identify_injectors` screens `OIL`/`BIT` | Both use the same set (no-op on this data, confirmed by diffing regenerated output) |
| 10 | No `LICENSE`; Windows-only venv command; EUR/NPV metric cards clipped at normal widths; Petrinex redistribution terms unchecked | MIT `LICENSE`; Mac/Linux command; compact `$1.03B` / `4.08M m3` cards; terms checked, non-commercial use permitted, Crown copyright acknowledged |
| 11 | 21 Nabiye wells that started producing in May-Aug 2024 at 3,500-7,500 m3/month with no shut-in (SA-SAGD-like, no steam cycles) were fit as CSS: 7 of the 12 highest-NPV wells, 34% of Nabiye's NPV | `wells.py` flags continuous-process wells and leaves them out |
| 12 | 184 Mahihkan wells first reported in May 2026 (battery rate +16% that month) counted as "wells analyzed" with two months of data | Wells under 6 months of history are left out |
| 13 | A plant shutdown (Nabiye, Aug-Nov 2023) made every well dip and recover together, producing a wave of false cycle starts (67 in Nov 2023 vs a median of 27) | `outages.py` finds battery-wide dips; those months are interpolated for detection and dropped from fits |
| 14 | Steam cost was charged in the first production month although injection and soak keep a well off for 1-3 months | `steam_lead_months` (2, from the AER filings), cash flow starts at the spend |
| 15 | Cycle detection lived only in notebooks, with no tests | Moved to `src/petro_decline/cycles.py` with tests; regenerated output was identical |
| 16 | Nothing showed the main finding survives other ways of cutting cycles | `sensitivity_checks.py` reruns detection under five settings and splits the finding by well group |
| 17 | Cycle numbers read as lifetime numbers; the dashboard didn't say which wells were left out | Glossary and README say cycles count from Jan 2022; `NewInWindow` flag; overview lists exclusions |
| 18 | Sidetracks and redrills (well ID event suffix not 00) weren't flagged | `IsRedrill` flag; main finding unchanged without them |
| 19 | Petrinex volumes had never been compared with the operator's own figures | `validate_against_filings.py`: 0-5% difference for 2023-24 |
| 20 | Steam cost was a flat $200k per cycle, the biggest weakness in the economics | Real steam per cycle from Petrinex injection records (or ST53 scheme SOR x oil where a well has none), priced per m3 from gas price and fuel use |
| 21 | Cycles were inferred from production peaks even where the steam dates are on record | Wells with their own steam get one cycle per steam episode (`detect_steam_cycles`) |
| 22 | `data.py` dropped Petrinex's Hours, so a part-month shut-in looked like decline | Hours kept; partial-month downtime is masked from fits like outages (`downtime.py`) |
| 23 | The run's WTI lived only in a text report, read back with a pattern match | `economics_run.json` stores every assumption the NPVs were run at |
| 24 | The what-if WTI slider (then in the Streamlit app) opened at today's WTI while stored NPVs used an older price, so it showed a change with nothing touched | Slider opens at the run price; the latest quote is shown beside it |
| 25 | Data went stale until someone reran the pipeline by hand | Monthly GitHub Action reruns everything and commits the outputs |

The steam changes moved every headline number, so the pipeline was rerun in full on Petrinex data through Oct 2026 at WTI $86.72 (1 Dec 2026). The negative-NPV share fell from 17% to 0.6%.

## Documented, not fixed

| # | Issue | Where it's noted |
|---|---|---|
| 1 | Petrinex's Files API 404s before 2022-01; older data may exist elsewhere, not pursued | README > Limitations |
| 2 | Wells with no steam of their own (4,404 cycles, all Mahihkan) still use peak-detected cycles, and their steam is an ST53 scheme-SOR allocation, not a measurement | README > Limitations |
| 3 | LASER co-injection (~19 Mahihkan pads) and infill wells aren't modelled, no well-to-pad mapping | README > Limitations |
| 4 | Only 7 wells that started inside the window have a 1st-to-2nd cycle transition, too few to say anything about true early cycles | README > Key findings |
| 5 | The SA-SAGD identification is inferred (timing, rate, location, and 662k vs 584k m3 for the S01 pad), the filings list no well IDs | README > Key findings |
| 6 | The May 2026 Mahihkan well jump is assumed to be a reporting change, not confirmed | README > Limitations |
| 7 | Outage detection is data-driven; the 2022-operating-year filing is missing, Nabiye 2026-05 and Mahihkan 2022-02 are flagged without corroboration | README > Limitations |
| 8 | Steam cost per m3 uses an illustrative AECO gas price ($2/GJ), 2.8 GJ/m3 and a flat $2/m3 non-fuel charge; no carbon pricing. Negative-NPV share runs 0.5-1.3% across $1-6/GJ | README > Key findings |
| 9 | Per-cycle economics leave out shared pad and plant costs (water treatment, generator capital) | README > Limitations |
| 10 | No diluent accounting, WCS priced against raw bitumen | README > Limitations |
| 11 | No Crown royalty or abandonment/reclamation liability | README > Limitations |
| 12 | `curve_fit` unweighted; no mid-month convention | README > Limitations |
| 13 | `identify_injectors` could misclassify a well in an extended soak for the whole window | not spot-checked, likely rare |
| 14 | `config.yaml`'s differential/opex cite general ranges, not one dated source | acceptable for an illustrative assumption |
| 15 | EUR/NPV still project across shut-in and outage months excluded from the fit | README > Methodology notes |
| 16 | USD stated, no CAD conversion; nominal 10% discount rate applied to flat cash flows | README > Limitations |
| 17 | R2 >= 0.5 threshold isn't validated (0.7 keeps 67% of cycles and 69% of NPV) | README > Limitations |
| 18 | About 80% of steam-anchored cycles are low confidence, mostly too few producing months before the next steam job | README > Key findings |
| 19 | ST53 is scheme-wide (all Imperial Cold Lake plants), not battery-specific | README > Limitations |

---

Found by going back through the Arps forms, EUR math, bbl/m3 conversion, discount convention, cycle-detection assumptions and well selection line by line against the actual code, the raw Petrinex data and Imperial's AER filings, and clicking through the live web app myself.
