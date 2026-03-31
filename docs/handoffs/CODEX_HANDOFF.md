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

### Files Touched

- `auctionmaster/env.py`
- `auctionmaster/config.py`
- `auctionmaster/cli.py`
- `auctionmaster/api_client.py`
- `auctionmaster/features.py`
- `auctionmaster/recommend.py`
- `auctionmaster/ingest.py`
- `auctionmaster/db.py`
- `auctionmaster/train.py`
- `scripts/api_watcher.py`
- `scripts/supplement_watcher.py`
- `README.md`
- `docs/REPO_GUIDE.md`
- `docs/GLOSSARY.md`
- `docs/STATUS.md`
- `tests/test_foundation_smoke.py`
- `tests/test_ingest_db_smoke.py`
- `sample_notice.json`

### Commands Run

- `python -m pip install -r requirements.txt`
- `python -c "import streamlit; print(streamlit.__version__)"`
- `python main.py --help`
- `python -m unittest tests.test_foundation_smoke -v`
- `python -m unittest tests.test_ingest_db_smoke -v`

### Risks

- lower-priority modules such as `api_client.py` and some legacy scripts still contain garbled comments from old encoding damage
- test coverage is still smoke-level and does not yet cover CLI execution paths or training-output assertions
- the current work is on branch `feature/smoke-tests-foundation`; PR has not been opened yet

### Next Step

- extend tests into CLI execution paths and training-output assertions, then open a PR from `feature/smoke-tests-foundation`
