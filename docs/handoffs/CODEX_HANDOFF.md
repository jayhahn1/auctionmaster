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

### Files Touched

- `auctionmaster/env.py`
- `auctionmaster/config.py`
- `auctionmaster/cli.py`
- `auctionmaster/api_client.py`
- `auctionmaster/features.py`
- `auctionmaster/recommend.py`
- `auctionmaster/ingest.py`
- `auctionmaster/quality.py`
- `auctionmaster/validation.py`
- `auctionmaster/db.py`
- `auctionmaster/train.py`
- `auctionmaster/ui/app.py`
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

### Branch / PR

- branch: `feature/smoke-tests-foundation`
- latest commit: `cbabba5` (`Stabilize core workflows and add operator reporting`)
- PR: [#1](https://github.com/jayhahn1/auctionmaster/pull/1)

### Risks

- test coverage is still smoke-level and does not yet cover live API calls or end-to-end scheduled workflows
- validation reporting is retrospective and currently samples recent rows rather than running a full rolling time split
- the current work is on branch `feature/smoke-tests-foundation`; PR #1 is open and waiting for review

### Next Step

- persist report artifacts and add run-history comparisons so operators can review quality and validation trends over time
