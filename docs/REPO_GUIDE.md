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
- `train.py`: model training
- `recommend.py`: recommendation logic
- `ui/app.py`: Streamlit user interface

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

### Root wrappers

- `main.py`: compatibility wrapper to keep `python main.py ...` working
- `app.py`: compatibility wrapper to keep `streamlit run app.py` working

## Runtime Configuration

- `.env.example` documents the expected local configuration keys
- `.env` is auto-loaded by `auctionmaster.config`
- `python main.py doctor` is the fastest way to verify that the API key, DB path, model path, and core packages are ready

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
