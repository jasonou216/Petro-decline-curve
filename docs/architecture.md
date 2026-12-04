# Architecture

```mermaid
flowchart TB
    Petrinex(("Petrinex<br/>public API"))
    EIA(("EIA<br/>public API"))
    ST53(("AER ST53<br/>scheme report"))

    subgraph Pipeline["Offline pipeline (notebooks/ + src/petro_decline)"]
        DataPy["data.py<br/>oil, Hours, steam"]
        SteamPy["steam.py<br/>episodes, ST53 SOR"]
        DowntimePy["downtime.py<br/>partial-month shut-ins"]
        WellsPy["wells.py<br/>eligibility flags"]
        OutagesPy["outages.py<br/>plant outage months"]
        CyclesPy["cycles.py<br/>cycle detection"]
        DeclinePy["decline.py"]
        EurPy["eur.py"]
        EconomicsPy["economics.py"]
    end

    Processed[("data/processed/<br/>*_well_level.csv, *_steam.csv")]
    CycleSteam[("cycle_steam_full.csv")]
    RunJson[("economics_run.json")]
    Profiles[("well_profiles.csv")]
    CyclesFull[("cycles_full.csv")]
    FitsFull[("decline_fits_full.csv")]
    EconFull[("decline_economics_full.csv")]

    Petrinex -->|production data| DataPy
    DataPy -->|"filtered in memory,<br/>raw file never written to disk"| Processed
    Processed --> WellsPy
    WellsPy --> Profiles
    Processed --> OutagesPy
    Processed --> SteamPy
    Processed --> DowntimePy
    ST53 --> SteamPy
    SteamPy -->|steam episodes anchor cycles| CyclesPy
    DowntimePy -->|downtime interpolated| CyclesPy
    DowntimePy -.->|downtime dropped| DeclinePy
    SteamPy -->|own steam or scheme SOR x oil| CycleSteam
    CycleSteam --> EconomicsPy
    Processed -->|monthly series| CyclesPy
    Profiles -->|eligible wells| CyclesPy
    OutagesPy -->|outage months interpolated| CyclesPy
    CyclesPy --> CyclesFull
    CyclesFull -->|fittable cycles| DeclinePy
    OutagesPy -.->|outage months dropped| DeclinePy
    DeclinePy --> FitsFull
    FitsFull -->|high-confidence subset| EurPy
    EurPy -->|EUR| EconomicsPy
    EIA -.->|live price,<br/>config.yaml fallback| EconomicsPy
    EconomicsPy --> EconFull
    EconomicsPy --> RunJson

    BiExport["bi_export.py"]
    BiCsvs[("bi_exports/*.csv")]
    Pbix["Power BI report<br/>(.pbix)"]
    BuildSite["build_site.py"]
    SiteData[("site/data/*.json")]
    Site["site/ (SteamCycle web app,<br/>Cloudflare Pages)"]

    Profiles --> BiExport
    CyclesFull --> BiExport
    FitsFull --> BiExport
    EconFull --> BiExport
    BiExport --> BiCsvs
    BiCsvs -->|refresh in Power BI Desktop| Pbix
    EconFull --> BuildSite
    CycleSteam --> BuildSite
    RunJson --> BuildSite
    Processed --> BuildSite
    BuildSite --> SiteData --> Site
    EIA -.->|latest price,<br/>what-if panel| BuildSite
```

The whole chain runs from `scripts/run_pipeline.sh`. `.github/workflows/refresh-data.yml` runs it monthly (and only `build_site.py` every weekday, for the latest WTI), tests the result, and commits it; Cloudflare Pages redeploys the site from that commit.

The web app never runs Python. `build_site.py` packs the pipeline's outputs into JSON (one file per battery, plus `meta.json` with the assumptions the NPVs were run at and the latest WTI), and `site/econ.js` re-implements `economics.cycle_cash_flows` so the what-if sliders can reprice in the browser; `site/econ.test.mjs` fails if the two disagree. `bi_export.py` only ever reads already-computed CSVs, it has no API or pricing dependency of its own.

`wells.py` decides which producers enter the analysis (continuous-process wells, wells with under six months of history and tiny wells are left out) and flags sidetracks and wells that started inside the data window. `outages.py` finds months where a whole battery dropped well below its own baseline, so a plant shutdown isn't read as a wave of re-steams.
