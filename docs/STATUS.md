# Status

## Purpose

Use this file as the rolling execution log for the repository.
Update it after each meaningful implementation step so anyone can see:

- what was just completed
- what is currently true
- what should happen next
- what remains blocked or risky

## Update Rule

After a meaningful step, update:

1. `Last Updated`
2. `Completed Recently`
3. `Next Up`
4. `Open Risks`

`ROADMAP.md` stays strategic.
Handoff files stay agent-specific.
This file is the operational checkpoint.

## Last Updated

- 2026-04-03 Asia/Seoul (Phase 2 validation reporting)

## Completed Recently

- repository tree restructured into `auctionmaster/`, `scripts/`, and `docs/`
- root compatibility wrappers retained for CLI and Streamlit entrypoints
- Streamlit dependencies installed and a new app shell added
- `.env` auto-loading introduced through `auctionmaster/env.py`
- hardcoded fallback API key removed from runtime config
- `python main.py doctor` added for environment checks
- branch and PR policy documented across repository docs
- unittest-based smoke tests added for config loading, `doctor`, and recommendation flow
- rolling progress now tracked on branch `feature/smoke-tests-foundation`
- `sample_notice.json` normalized back to valid UTF-8 JSON
- recommendation/runtime strings cleaned in `auctionmaster/recommend.py`
- Korean region inference repaired and covered by tests in `auctionmaster/features.py`
- runtime-facing strings and docs cleaned in `auctionmaster/ingest.py`, `auctionmaster/db.py`, and `auctionmaster/train.py`
- ingest normalization and SQLite helpers now have smoke coverage
- `auctionmaster/api_client.py` cleaned to readable English runtime/docs while preserving API behavior
- API client smoke tests added for item extraction, XML fallback, and pagination
- CLI training smoke test now verifies model bundle output from a seeded SQLite database
- `scripts/auto_collector.py` rewritten into readable English and restored to a valid runnable state
- `scripts/enrich_est_price.py` rewritten into readable English and restored to a valid runnable state
- additional CLI smoke coverage added for `build`, `stats`, and `recommend --output`
- operator scripts now pass direct `py_compile` checks for the cleaned entrypoints
- remaining watcher/enrichment scripts under `scripts/` rewritten into readable English
- script smoke tests added for watcher health checks, date parsing, and est-price reconstruction helpers
- all cleaned operational scripts now pass direct `py_compile` checks
- `auctionmaster/quality.py` added for repository-native database quality reporting
- `python main.py quality-report` added with text/json output and file export support
- data quality smoke tests added for completeness, anomaly detection, and CLI rendering
- roadmap current priority updated to reflect the Phase 2 validation shift
- build and train runs now persist execution metadata into SQLite
- quality reports now include the latest recorded build/train run status
- run metadata smoke tests added for completed and failed training/build cases
- `auctionmaster/validation.py` added for retrospective calibration and backtest reporting
- `python main.py validation-report` added with text/json output and scope defaults from the latest train run
- validation smoke tests added for report building, CLI rendering, and JSON export
- Streamlit now exposes a `Reports` tab for quality and validation snapshots
- UI smoke tests added for Streamlit-facing quality and validation report loaders

## Current Baseline

- package structure is in place
- operator scripts live under `scripts/`
- core docs exist for repo guide, glossary, roadmap, and handoffs
- Streamlit app is runnable
- environment validation exists
- smoke tests cover the refactored foundation without needing live API calls or a trained model file
- sample payload is valid again and recommendation-path runtime strings are readable
- ingest, DB, and training modules are readable again at the runtime/docstring level
- API client runtime/docs are readable again
- smoke coverage now reaches config, recommendation, ingest normalization, region filtering, SQLite setup, API pagination, XML fallback, and CLI training output
- `auto_collector.py` and `enrich_est_price.py` are readable and syntactically valid again
- smoke coverage now reaches the main CLI command paths except for live API-backed execution
- the full `scripts/` operator workflow set is now readable and syntactically valid
- smoke coverage now reaches core package logic, major CLI paths, and deterministic script helpers
- a first Phase 2 data quality report now exists at the package and CLI level
- smoke coverage now reaches data quality reporting in addition to the earlier CLI/script foundation
- build/train execution history is now recorded inside the repository database schema
- quality reports can now be tied to concrete build/train executions instead of raw table state alone
- a first repository-native validation report now exists for calibration and retrospective backtest review
- operators can now view quality and validation snapshots directly in the Streamlit app
- smoke coverage now reaches Streamlit-facing report loaders in addition to CLI/module report paths

## Next Up

- persist quality and validation report artifacts so runs can be compared over time
- add run-history views for build/train metadata inside the Streamlit operator UI
- start a first drift-oriented summary using month-over-month validation periods

## Open Risks

- smoke coverage exists, but broader regression coverage is still missing
- live API-backed workflows still depend on a valid `.env` and external service health
- DB and model artifacts are not present in a fresh clone until a build/train run is executed
- API-backed workflows cannot run until `.env` contains a valid `G2B_API_KEY`
- validation snapshots are retrospective and currently sample the most recent rows instead of running full rolling time splits
