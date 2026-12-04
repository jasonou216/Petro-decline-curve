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

    App["app.py<br/>(Streamlit dashboard)"]
    BiExport["bi_export.py"]
    BiCsvs[("bi_exports/*.csv")]
    Pbix["Power BI report<br/>(.pbix)"]
    BuildSite["build_site.py"]
    SiteData[("site/data/*.json")]
    Site["site/<br/>(static web app,<br/>Cloudflare Pages)"]

    Processed --> App
    Profiles --> App
    CyclesFull --> App
    FitsFull --> App
    EconFull --> App
    EIA -.->|live price,<br/>what-if panel| App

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
    RunJson --> App
```

The whole chain runs from `scripts/run_pipeline.sh`. `.github/workflows/refresh-data.yml` runs it monthly (and only `build_site.py` weekly, for the latest WTI), tests the result, and commits it; Cloudflare Pages and Streamlit Community Cloud redeploy from that commit.

`app.py` reads the committed CSVs for its headline numbers, but also calls `decline.py` and `economics.py` directly at runtime (redrawing fitted curves, live what-if repricing), it isn't purely a static-file reader. `bi_export.py` only ever reads already-computed CSVs, it has no API or pricing dependency of its own.

`wells.py` decides which producers enter the analysis (continuous-process wells, wells with under six months of history and tiny wells are left out) and flags sidetracks and wells that started inside the data window. `outages.py` finds months where a whole battery dropped well below its own baseline, so a plant shutdown isn't read as a wave of re-steams.
