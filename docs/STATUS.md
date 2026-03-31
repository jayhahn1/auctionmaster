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

- 2026-03-31 Asia/Seoul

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

## Current Baseline

- package structure is in place
- operator scripts live under `scripts/`
- core docs exist for repo guide, glossary, roadmap, and handoffs
- Streamlit app is runnable
- environment validation exists
- smoke tests cover the refactored foundation without needing live API calls or a trained model file
- sample payload is valid again and recommendation-path runtime strings are readable
- ingest, DB, and training modules are readable again at the runtime/docstring level
- smoke coverage now reaches config, recommendation, ingest normalization, region filtering, and SQLite setup

## Next Up

- clean up remaining garbled comments and strings in lower-priority modules such as `api_client.py` and legacy scripts
- expand tests beyond smoke coverage into CLI command cases and training-output assertions
- begin Phase 2 data-quality and validation scaffolding

## Open Risks

- smoke coverage exists, but broader regression coverage is still missing
- some legacy source comments are still encoding-damaged
- DB and model artifacts are not present in a fresh clone until a build/train run is executed
- API-backed workflows cannot run until `.env` contains a valid `G2B_API_KEY`
