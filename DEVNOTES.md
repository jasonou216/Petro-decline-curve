# Project notes

Working notes on how this project is organized, mostly for my own reference (e.g. before an interview).

## Context

Pulls Alberta well production data from Petrinex, detects individual production cycles per well, fits Arps decline curves to each cycle, calculates EUR, layers on NPV/IRR economics, presents it all in SteamCycle, a static web app (`site/`), with a Power BI companion report. Two Cold Lake CSS batteries: Mahihkan 02-21 (`ABBT0051212`) and Nabiye 11-23 (`ABBT0119087`), see `TARGET_BATTERIES` in `data.py`.

**Cold Lake is a CSS (Cyclic Steam Stimulation) thermal asset, not a conventional play.** Wells cycle through steam/soak/produce repeatedly, no standard continuous Arps decline. Well-level and pad-level (summed across a battery) fitting were both tried and rejected once plotted, wells sawtooth rather than decline smoothly, and pad-level aggregation just hides the cycling. What matches the data: detect each steam-soak-produce cycle per well, fit Arps to each cycle independently.

## Commands

```bash
# Activate the environment (Windows)
.venv\Scripts\activate

# Install/update dependencies
pip install -r requirements.txt
pip install -e .


# Full refresh (Petrinex pull -> ... -> site/data); --skip-pull reuses downloaded months
bash scripts/run_pipeline.sh

# Serve the static web app locally
python -m http.server 8600 --directory site

# Run all tests (Python, then the browser economics vs the Python output)
pytest
node --test site/

# Run a single test file / test
pytest tests/test_decline.py
pytest tests/test_decline.py::test_hyperbolic_fit -v
```

No linter/formatter configured yet, if I add one (ruff, black), update this section.

## Architecture

Source lives under `src/petro_decline/` (src-layout, installed editable via `pyproject.toml`, so `import petro_decline` works from tests and notebooks without path hacks).

1. **`data.py`**: pulls raw Petrinex records, cleans into per-well monthly production. Only module that knows Petrinex's API/file format. Each monthly file is a ~120MB province-wide dump, double-zipped; `load_and_filter_month` filters entirely in memory, never writes the full file to disk, only the small filtered results (`data/processed/monthly/{year_month}_filtered_v2.csv` and `_steam_v2.csv`, which double as resume checkpoints). Production rows are `ActivityID == 'PROD'`, `FromToIDType == 'WI'`, keeping `Hours`; steam rows are `ActivityID == 'INJ'`, `ProductID == 'STEAM'` province-wide, later matched to the batteries' wells (`steam_for_wells`). `--refresh-recent N` re-pulls the last N months, which operators amend; `identify_injectors` flags zero/near-zero OIL/BIT wells, including wells with no OIL/BIT rows at all. Public Files API only serves 2022-01 onward, so `--start` defaults there.
2. **`steam.py`, `downtime.py`**: `steam.py` groups a well's steam months into episodes (gap of at most one month), stores each episode's monthly schedule as text (`"0:1200;1:900"`), and reads the AER ST53 workbooks (`scripts/fetch_st53.py` downloads them) into a monthly scheme SOR. `downtime.py` turns Petrinex Hours into uptime and flags partial-month shut-ins (uptime < 50% with no steam within two months).
3. **`wells.py`, `outages.py`, `cycles.py`**: decide what gets analyzed, then find the cycles. `wells.py` profiles each producer and drops continuous-process (SA-SAGD-like) wells, wells with under 6 months of history and tiny wells; it also flags sidetracks (event suffix not `00`) and wells that started inside the window. `outages.py` flags months where a battery ran well below its own rolling baseline; those months are interpolated before peak finding and dropped from fits. `cycles.py` has two detectors: `detect_steam_cycles` for wells with their own steam (one cycle per steam episode, decline from the oil peak within six months of the episode ending) and `detect_cycles`, peak detection with relative/local prominence, minimum spacing and startup-ramp exclusion, for wells without. `notebooks/detect_cycles_full.py` runs them and writes `cycles_full.csv` (with `cycle_basis`), `well_profiles.csv`, `outage_months.csv` and `downtime_months.csv`. `notebooks/steam_attribution_full.py` then gives every cycle its steam: its own episode, or the ST53 scheme SOR x cycle oil (`cycle_steam_full.csv`).
4. **`decline.py`**: fits exponential/hyperbolic/harmonic per cycle, picks the best by AICc (not raw R2 or plain AIC, both biased toward hyperbolic's extra parameter, especially at small n). Flags `low_confidence` if too short, poor R2, or a parameter pinned at its bound.
5. **`eur.py`**: sums a fitted curve's monthly predicted volume over the cycle's own duration (not an economic limit).
6. **`economics.py`**: per-cycle NPV/IRR/payback from monthly production, live WTI (EIA API, `config.yaml` fallback), rolled up per well. Steam is paid per m3 (fuel GJ x gas price + non-fuel) in the months of its schedule; production starts at the cycle's steam-to-peak lead. `economics_full.py` writes the assumptions it ran at to `notebooks/output/economics_run.json`, which `scripts/build_site.py` reads, so the web app's what-if panel starts from the stored NPVs.
7. **`bi_export.py`**: reshapes the same pipeline outputs (2-5 above) into a star schema for the Power BI companion report (`bi_exports/dim_battery.csv`, `dim_well.csv`, `fact_cycle.csv`, `fact_well_month.csv`), doesn't recompute anything. Run with `python -m petro_decline.bi_export`. DAX measures for the Power BI side live in `docs/power_bi_measures.md`, not in this repo as a `.pbix`, since that's a binary file I build by hand in Power BI Desktop.

`site/` is the static web app (Cloudflare Pages, no build step). `scripts/build_site.py` exports `site/data/meta.json` and one `wells_<battery>.json` per battery; `site/econ.js` re-implements `economics.cycle_cash_flows` so the browser can reprice without a server, and `site/econ.test.mjs` fails if it drifts from the Python NPVs by more than a cent. `.github/workflows/refresh-data.yml` reruns `scripts/run_pipeline.sh` monthly and commits the outputs, which redeploys the site. The earlier Streamlit dashboard (`app.py`) was retired once the web app covered everything it did; it's in the git history.

`data/raw/` is unused (downloads filtered in memory, never written there); `data/processed/` holds checkpoints and per-battery well-level and steam output, gitignored except the files the app and site read at runtime (`*_well_level.csv`, `*_steam.csv`, `injector_wells.csv`). `data/raw/st53/` holds the downloaded ST53 workbooks (gitignored). `notebooks/` holds the full-scale runners and checks (`sensitivity_checks.py` reruns detection under other settings and splits the key finding by well group); logic that is validated moves into `src/petro_decline/` with a test.

## Coding conventions

- Type hints on all function signatures.
- Docstrings on all public functions, this is a portfolio piece I need to walk an interviewer through.
- Small, independently testable functions (curve-fitting math separate from data loading separate from plotting).
- Every module in `src/petro_decline/` has a corresponding `tests/test_*.py`.
