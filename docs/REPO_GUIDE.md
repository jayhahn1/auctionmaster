# Repo Guide

## Purpose

This guide explains how the repository is organized after the structural cleanup.

## Directory Ownership

### `auctionmaster/`

Primary application package.
Anything that is imported by other Python modules should live here.

- `cli.py`: command-line entrypoint logic
- `api_client.py`: G2B API integration
- `config.py`: environment-driven configuration
- `env.py`: `.env` discovery and loading
- `db.py`: SQLite schema and data access
- `features.py`: feature preparation
- `ingest.py`: collection and normalization flow
- `quality.py`: data quality reporting and readiness summaries
- `reporting.py`: shared report comparison helpers for CLI and Streamlit
- `train.py`: model training
- `validation.py`: retrospective calibration and backtest reporting
- `recommend.py`: recommendation logic
- `ui/app.py`: Streamlit user interface, including operator report views
  The reports view now covers quality/validation outputs, monthly drift summary, saved validation trend review, snapshot history, latest-or-selected snapshot comparison, saved snapshot-pair comparison, and build/train run history.

### `scripts/`

Operational scripts that orchestrate workflows around the package.
These are intentionally thin and should call into `auctionmaster/` whenever possible.

- collectors
- enrichers
- watchers
- post-build automation

### `docs/`

Repository memory and operating documentation.
If the team changes the structure or workflow, update docs in the same change.

- `ROADMAP.md`: strategic plan and milestone direction
- `STATUS.md`: rolling execution log for what was finished and what remains
- `handoffs/`: agent-specific transition notes

### `tests/`

Lightweight regression coverage for the refactored foundation.
Keep fast smoke tests here so structural changes can be checked without live API calls.
- `test_foundation_smoke.py`: config, doctor, recommendation path, sample payload
- `test_ingest_db_smoke.py`: ingest normalization, region filtering, SQLite helpers
- `test_api_client_smoke.py`: API pagination, body extraction, XML fallback
- `test_train_cli_smoke.py`: training bundle output path
- `test_cli_commands_smoke.py`: build, stats, recommend, and run-history CLI flows
- `test_scripts_smoke.py`: deterministic helper coverage for operator scripts
- `test_quality_report_smoke.py`: data quality report module and CLI output
- `test_report_history_smoke.py`: saved report snapshots, selected-snapshot comparison, snapshot-pair CLI comparison, validation trend CLI output, and report-history CLI output
- `test_run_metadata_smoke.py`: build/train metadata persistence through real flow entrypoints
- `test_validation_report_smoke.py`: validation report module, drift summary, and CLI output
- `test_ui_reports_smoke.py`: Streamlit-facing report loaders for quality, validation, drift, saved validation trend, snapshot-pair comparison, and run-history views

### Root wrappers

- `main.py`: compatibility wrapper to keep `python main.py ...` working
- `app.py`: compatibility wrapper to keep `streamlit run app.py` working

## Branch And PR Policy

- do not push directly to `main`
- create a working branch for each meaningful change
- open a pull request for review and merge tracking
- include validation notes and risks in the PR description or handoff

This policy applies to both human contributors and coding agents.

## Runtime Configuration

- `.env.example` documents the expected local configuration keys
- `.env` is auto-loaded by `auctionmaster.config`
- `python main.py doctor` is the fastest way to verify that the API key, DB path, model path, and core packages are ready

## Progress Tracking Convention

- use `docs/ROADMAP.md` for phase-level planning
- use `docs/STATUS.md` for step-by-step execution updates
- use handoff docs for agent reasoning, ownership, and transfer notes

If a step materially changes repository state, update `docs/STATUS.md` in the same change.

## Verification Convention

- use `python -m unittest tests.test_foundation_smoke -v` as the minimum regression check after foundational changes
- use `python -m unittest tests.test_ingest_db_smoke -v` after touching ingest or SQLite behavior
- use `python -m unittest tests.test_quality_report_smoke -v` after touching data-quality reporting
- use `python -m unittest tests.test_report_history_smoke -v` after touching report snapshot persistence or history rendering
- use `python -m unittest tests.test_run_metadata_smoke -v` after touching build/train run persistence
- use `python -m unittest tests.test_validation_report_smoke -v` after touching validation/backtest reporting
- use `python -m unittest tests.test_ui_reports_smoke -v` after touching Streamlit report loaders or current-vs-snapshot comparisons
- add broader test coverage as ingest, training, and UI flows are stabilized

## Rules For New Files

Put new code in:

- `auctionmaster/` if it is importable product logic
- `scripts/` if it is an operator workflow or job runner
- `docs/` if it explains the system, process, or business context

Avoid placing new long-lived Python modules in the repository root.

## Encoding Policy

- source and docs should be saved as UTF-8 without BOM
- line endings should be LF unless a platform-specific script requires otherwise
- CLI-facing text should prefer plain English when cross-platform terminal behavior is uncertain

## Data And Artifact Conventions

Artifacts remain in the repository root for now:

- `g2b_data.db`
- `g2b_model.pkl`
- logs
- temporary model files
- collection state files

This keeps old scripts and existing operator habits stable.

## Recommended Next Refactors

- move shared path constants into a dedicated helper module
- add tests for CLI, ingest normalization, and recommendation math
- split the Streamlit app into smaller UI modules
- add richer validation around data freshness, model freshness, and API health
- add retention or pruning rules for saved report snapshots as history volume grows
- add richer run-history comparisons on top of the persisted build/train metadata and saved report snapshots
- split report comparison rendering into smaller UI helpers if the Reports tab grows much further
