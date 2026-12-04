#!/usr/bin/env bash
# Full refresh: Petrinex pull -> cycles -> fits -> steam -> economics -> exports.
# Usage: bash scripts/run_pipeline.sh [--skip-pull]
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python}"

if [[ "${1:-}" != "--skip-pull" ]]; then
  # Petrinex amends recent months, so the last 3 are always fetched again.
  "$PY" -m petro_decline.data --refresh-recent 3
  "$PY" scripts/fetch_st53.py
fi
"$PY" notebooks/detect_cycles_full.py
"$PY" notebooks/fit_declines_full.py
"$PY" notebooks/cycle_degradation_comparison.py
"$PY" notebooks/steam_attribution_full.py
"$PY" notebooks/economics_full.py
"$PY" -m petro_decline.bi_export
"$PY" scripts/build_site.py
