# Codex Handoff

## Purpose

Use this document when Codex completes a structural or implementation-heavy change and needs to hand the repository to another agent or developer.

## Required Sections

### Completed

- what changed
- why it changed

### Files Touched

- list the files added or edited

### Commands Run

- record validation commands

### Branch / PR

- record the working branch name
- record whether a PR has been opened
- do not hand off work as "done" if it was pushed directly to `main`

### Status Sync

- update `docs/STATUS.md` when the completed step changes repository state
- keep this handoff focused on implementation context, not the rolling project checklist

### Risks

- note anything not yet validated

### Next Step

- provide the single best next action

## Current Baseline

The repository has been restructured into:

- `auctionmaster/` for application code
- `scripts/` for operator workflows
- `docs/` for project memory

Root compatibility wrappers should remain in place unless the team explicitly retires them.
Normal delivery should happen through a feature branch and pull request, not a direct push to `main`.

## Latest Snapshot

### Completed

- added a rebuilt Streamlit shell with recommendation, bid log, and docs views
- installed runtime dependencies including Streamlit
- added `.env` auto-loading via `auctionmaster/env.py`
- removed the hardcoded fallback API key from `auctionmaster/config.py`
- added `python main.py doctor` for local environment checks
- added foundation smoke tests for config loading, doctor, and recommendation flow
- restored a valid `sample_notice.json` and cleaned recommendation-path runtime strings
- repaired Korean region inference in `auctionmaster/features.py`
- cleaned runtime-facing strings and docstrings in `auctionmaster/ingest.py`, `auctionmaster/db.py`, and `auctionmaster/train.py`
- added ingest/DB smoke tests for normalization, filtering, and SQLite setup
- rewrote `auctionmaster/api_client.py` docstrings/comments in English without changing the public API surface
- added API client smoke tests for response-shape normalization, XML fallback, and pagination
- added a CLI training smoke test that seeds SQLite data and asserts a model bundle is written
- rewrote `scripts/auto_collector.py` in readable English and restored valid incremental collection flow
- rewrote `scripts/enrich_est_price.py` in readable English and restored valid est-price backfill flow
- added CLI smoke tests for `build`, `stats`, and `recommend --output`
- rewrote the remaining watcher/enrichment scripts in `scripts/` to readable English
- added script smoke tests for watcher health checks, date parsing, and est-price reconstruction helpers
- added `auctionmaster/quality.py` and a `quality-report` CLI command for database completeness and anomaly reporting
- added smoke tests for quality report generation and CLI text/json output
- added persisted build/train run metadata to the SQLite schema and wired it into `run_build` / `run_train`
- updated `quality-report` to include the latest build/train execution summary
- added smoke tests for successful and failed run metadata persistence
- added `auctionmaster/validation.py` and a `validation-report` CLI command for retrospective calibration and backtest reporting
- defaulted validation scope to the latest recorded train run when explicit filters are not provided
- surfaced quality and validation snapshots in the Streamlit `Reports` tab
- added smoke tests for validation report generation, CLI rendering, JSON export, and Streamlit-facing report loaders
- added SQLite-backed `report_snapshots` persistence for saved quality and validation outputs
- added `report-history` CLI output plus `--save` support for `quality-report` and `validation-report`
- extended the Streamlit `Reports` tab with explicit snapshot-save actions and recent history tables
- added smoke tests for report snapshot persistence/history and for UI-side history round-trips
- added `auctionmaster/reporting.py` for shared current-vs-snapshot comparison logic
- current quality and validation reports now compare themselves to the latest saved snapshot of the same type
- extended CLI and Streamlit output to show the latest-snapshot comparison block when history exists
- added smoke tests for CLI/UI comparison behavior on top of the saved snapshot flows
- added `list_build_runs` / `list_train_runs` helpers for ordered run metadata history
- extended the Streamlit `Reports` tab with build/train run history tables and summary metrics
- added smoke coverage for run-history ordering and UI run-history loaders
- added a first monthly drift summary to validation reports using recent month buckets and a short rolling baseline
- extended the validation CLI and Streamlit report views to surface drift status and per-metric monthly deltas
- added a terminal-side `run-history` CLI command so operators can review build/train executions without Streamlit
- expanded CLI and validation smoke tests to cover drift output and run-history rendering
- added selected-snapshot comparison for quality and validation reports in both CLI and Streamlit
- added snapshot lookup helpers so report comparison is no longer limited to the latest saved snapshot
- expanded report-history and UI smoke tests to cover selected-snapshot comparison flows
- added workspace-level VS Code Python settings so `.env` values can be injected into integrated terminals
- added `snapshot-compare` CLI output for direct saved snapshot vs saved snapshot diffs
- extended the Streamlit `Reports` tab with saved snapshot-pair comparison for both quality and validation history
- expanded report-history/UI smoke tests to cover saved snapshot-pair comparison flows
- added `validation-trend` CLI output for saved validation snapshot trend review
- extended the Streamlit `Reports` tab with a saved validation trend summary derived from snapshot history
- expanded report-history/UI smoke tests to cover saved validation trend flows

### Files Touched

- `auctionmaster/env.py`
- `auctionmaster/config.py`
- `auctionmaster/cli.py`
- `auctionmaster/api_client.py`
- `auctionmaster/features.py`
- `auctionmaster/recommend.py`
- `auctionmaster/ingest.py`
- `auctionmaster/quality.py`
- `auctionmaster/reporting.py`
- `auctionmaster/validation.py`
- `auctionmaster/db.py`
- `auctionmaster/train.py`
- `auctionmaster/ui/app.py`
- `tests/test_report_history_smoke.py`
- `scripts/auto_collector.py`
- `scripts/api_watcher.py`
- `scripts/base_amount_watcher.py`
- `scripts/enrich_base_amount.py`
- `scripts/enrich_est_price.py`
- `scripts/post_build.py`
- `scripts/supplement_enrich.py`
- `scripts/supplement_watcher.py`
- `README.md`
- `docs/REPO_GUIDE.md`
- `docs/ROADMAP.md`
- `docs/GLOSSARY.md`
- `docs/STATUS.md`
- `docs/handoffs/CODEX_HANDOFF.md`
- `tests/test_foundation_smoke.py`
- `tests/test_ingest_db_smoke.py`
- `tests/test_api_client_smoke.py`
- `tests/test_train_cli_smoke.py`
- `tests/test_cli_commands_smoke.py`
- `tests/test_scripts_smoke.py`
- `tests/test_quality_report_smoke.py`
- `tests/test_run_metadata_smoke.py`
- `tests/test_validation_report_smoke.py`
- `tests/test_ui_reports_smoke.py`
- `tests/test_report_history_smoke.py`
- `sample_notice.json`

### Commands Run

- `python -m pip install -r requirements.txt`
- `python -c "import streamlit; print(streamlit.__version__)"`
- `python main.py --help`
- `python -m unittest tests.test_foundation_smoke -v`
- `python -m unittest tests.test_ingest_db_smoke -v`
- `python -m unittest tests.test_foundation_smoke tests.test_ingest_db_smoke tests.test_api_client_smoke tests.test_train_cli_smoke -v`
- `python -m unittest tests.test_foundation_smoke tests.test_ingest_db_smoke tests.test_api_client_smoke tests.test_train_cli_smoke tests.test_cli_commands_smoke -v`
- `python -m py_compile scripts/auto_collector.py scripts/enrich_est_price.py`
- `python -m unittest tests.test_foundation_smoke tests.test_ingest_db_smoke tests.test_api_client_smoke tests.test_train_cli_smoke tests.test_cli_commands_smoke tests.test_scripts_smoke -v`
- `python -m py_compile scripts/api_watcher.py scripts/base_amount_watcher.py scripts/enrich_base_amount.py scripts/enrich_est_price.py scripts/auto_collector.py scripts/post_build.py scripts/supplement_enrich.py scripts/supplement_watcher.py`
- `python -m unittest tests.test_foundation_smoke tests.test_ingest_db_smoke tests.test_api_client_smoke tests.test_train_cli_smoke tests.test_cli_commands_smoke tests.test_scripts_smoke tests.test_quality_report_smoke -v`
- `python -m py_compile auctionmaster/quality.py auctionmaster/cli.py`
- `python main.py --help`
- `python -m unittest tests.test_run_metadata_smoke tests.test_quality_report_smoke tests.test_train_cli_smoke -v`
- `python -m py_compile auctionmaster/db.py auctionmaster/ingest.py auctionmaster/train.py auctionmaster/quality.py auctionmaster/cli.py`
- `python -m unittest tests.test_foundation_smoke tests.test_ingest_db_smoke tests.test_api_client_smoke tests.test_train_cli_smoke tests.test_cli_commands_smoke tests.test_scripts_smoke tests.test_quality_report_smoke tests.test_run_metadata_smoke -v`
- `python -m unittest tests.test_validation_report_smoke tests.test_run_metadata_smoke tests.test_quality_report_smoke -v`
- `python -m py_compile auctionmaster/validation.py auctionmaster/cli.py auctionmaster/recommend.py`
- `python -m unittest tests.test_foundation_smoke tests.test_ingest_db_smoke tests.test_api_client_smoke tests.test_train_cli_smoke tests.test_cli_commands_smoke tests.test_scripts_smoke tests.test_quality_report_smoke tests.test_run_metadata_smoke tests.test_validation_report_smoke tests.test_ui_reports_smoke -v`
- `python -m py_compile auctionmaster/ui/app.py`
- `python main.py --help`
- `python -m unittest tests.test_quality_report_smoke tests.test_validation_report_smoke tests.test_report_history_smoke tests.test_ui_reports_smoke -v`
- `python -m py_compile auctionmaster/db.py auctionmaster/cli.py auctionmaster/ui/app.py`
- `python main.py --help`
- `python -m py_compile auctionmaster/reporting.py auctionmaster/db.py auctionmaster/cli.py auctionmaster/ui/app.py`
- `python -m unittest tests.test_run_metadata_smoke tests.test_ui_reports_smoke -v`
- `python -m unittest tests.test_validation_report_smoke tests.test_cli_commands_smoke tests.test_ui_reports_smoke -v`
- `python -m py_compile auctionmaster/validation.py auctionmaster/cli.py auctionmaster/ui/app.py`
- `python -m unittest tests.test_report_history_smoke tests.test_ui_reports_smoke -v`
- `python -m py_compile auctionmaster/reporting.py auctionmaster/cli.py auctionmaster/ui/app.py`
- `Get-ChildItem -Force .vscode`
- `Test-Path .env`

### Branch / PR

- branch: `feature/report-history-snapshots`
- base context branch: `feature/smoke-tests-foundation`
- latest reviewed PR under the base branch: [#1](https://github.com/jayhahn1/auctionmaster/pull/1)
- follow-up PR for snapshot history work: not opened yet

### Risks

- test coverage is still smoke-level and does not yet cover live API calls or end-to-end scheduled workflows
- validation reporting is retrospective and currently samples recent rows rather than running a full rolling time split
- the new drift summary is intentionally lightweight and is based on month buckets rather than formal drift statistics or saved-snapshot trend analysis
- report snapshot retention is not yet managed for long-lived databases
- snapshot comparison now supports latest, selected, and saved-pair diffs, and validation history now has a first saved-trend summary
- run and snapshot history still do not support filtering, pagination, or retention management
- the workspace now enables `.env` injection for VS Code terminals, but a real `.env` file still has to be created locally
- the current work is on branch `feature/report-history-snapshots`; PR is not opened yet

### Next Step

- add richer rolling-window or chart-style validation trend views and start tying trend severity to explicit operator actions
