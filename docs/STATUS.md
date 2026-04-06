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

- 2026-04-06 Asia/Seoul (validation snapshot trend)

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
- SQLite-backed `report_snapshots` persistence added for quality and validation outputs
- `python main.py quality-report --save` and `python main.py validation-report --save` now persist report snapshots
- `python main.py report-history` added to review saved quality and validation snapshots from the CLI
- Streamlit `Reports` tab now supports saving snapshots and reviewing recent history tables
- report-history smoke tests added for CLI persistence/history flows
- UI smoke tests now cover saving and loading report history
- current quality and validation reports now compare themselves to the latest saved snapshot of the same type
- CLI report output now includes a comparison block when a prior snapshot exists
- Streamlit `Reports` tab now shows current-vs-latest comparison tables for saved report types
- a shared `auctionmaster/reporting.py` helper now owns report comparison logic
- smoke tests added for CLI and UI comparison flows on top of report snapshot history
- `list_build_runs` and `list_train_runs` helpers added for ordered run metadata history
- Streamlit `Reports` tab now exposes build/train run history tables and recent status summaries
- run metadata smoke tests now cover ordered history retrieval
- UI smoke tests now cover build/train run history loaders
- validation reports now include a first monthly drift summary against a short rolling baseline
- validation CLI output now renders a dedicated monthly drift section
- Streamlit `Reports` tab now shows validation drift status and per-metric monthly deltas
- `python main.py run-history` added for terminal-side build/train execution review
- CLI smoke tests now cover `run-history` text and JSON output
- validation/UI smoke tests now cover drift summary payloads
- quality and validation reports can now compare against a selected saved snapshot ID instead of only the latest snapshot
- Streamlit `Reports` tab now lets operators choose a saved snapshot for comparison
- report-history/UI smoke tests now cover selected-snapshot comparison flows
- added workspace-level `.vscode/settings.json` so VS Code Python terminals can load `${workspaceFolder}/.env`
- added `python main.py snapshot-compare` for direct saved snapshot vs saved snapshot diffs
- Streamlit `Reports` tab now supports comparing two saved snapshots without regenerating a current report
- report-history/UI smoke tests now cover saved snapshot-pair comparison flows
- added `python main.py validation-trend` for saved validation snapshot trend review
- Streamlit `Reports` tab now shows a saved validation trend summary derived from snapshot history
- report-history/UI smoke tests now cover saved validation trend flows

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
- report outputs can now be persisted as reusable snapshots inside SQLite
- operators can review recent saved report history from both the CLI and Streamlit UI
- operators can now see what changed since the last saved report without manually reading two snapshots side by side
- operators can now inspect recent build/train execution history without leaving the Streamlit workspace
- operators can now inspect build/train execution history from the CLI as well
- validation reporting now includes a first month-over-month drift signal instead of only raw period tables
- operators can now compare current report output against either the latest or a manually selected saved snapshot
- VS Code no longer needs a per-user fix for `python.terminal.useEnvFile` in this workspace
- operators can now compare two historical snapshots directly from either the CLI or Streamlit
- operators can now review how saved validation performance is moving across runs, not just within a single report

## Open Risks

- smoke coverage exists, but broader regression coverage is still missing
- live API-backed workflows still depend on a valid `.env` and external service health
- DB and model artifacts are not present in a fresh clone until a build/train run is executed
- API-backed workflows cannot run until `.env` contains a valid `G2B_API_KEY`
- validation snapshots are retrospective and currently sample the most recent rows instead of running full rolling time splits
- the current drift/trend layer is still lightweight: month-bucket drift and saved-snapshot trend exist, but not richer rolling windows or formal drift statistics
- report snapshot retention is not yet managed, so long-lived databases will accumulate history indefinitely
- snapshot comparison now supports current-vs-saved and saved-vs-saved flows, and validation history now has a first saved-trend summary
- run history and report history still lack filtering, pagination, and retention policies for long-lived operator databases
- `.env` itself is still not present in a fresh clone; the new workspace setting only ensures VS Code terminals will use it once created

## Next Up

- extend validation trend from simple baseline-vs-latest deltas into richer multi-snapshot charts or rolling windows
- consider adding filtering or pagination for `run-history`, `report-history`, and saved validation trend views
- consider tying saved validation trend severity to explicit retrain/review recommendations
