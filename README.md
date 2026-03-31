# AuctionMaster

AuctionMaster is a bid recommendation workspace for Korean public construction tenders.
The repository contains:

- data collection from the G2B public API
- feature preparation and model training
- bid recommendation logic with risk control
- Streamlit UI for monitoring, recommendation, and manual bid tracking
- operational scripts for collection, enrichment, and retraining

## Current Repository Layout

```text
auctionmaster/
  api_client.py
  cli.py
  config.py
  db.py
  env.py
  features.py
  ingest.py
  recommend.py
  train.py
  ui/
    app.py
scripts/
  auto_collector.py
  api_watcher.py
  base_amount_watcher.py
  enrich_base_amount.py
  enrich_est_price.py
  post_build.py
  supplement_enrich.py
  supplement_watcher.py
docs/
  GLOSSARY.md
  REPO_GUIDE.md
  ROADMAP.md
  STATUS.md
  handoffs/
    CLAUDE_HANDOFF.md
    CODEX_HANDOFF.md
tests/
  test_foundation_smoke.py
  test_ingest_db_smoke.py
main.py
app.py
sample_notice.json
requirements.txt
```

## Why The Tree Was Restructured

The repository previously mixed product code, operational scripts, and documentation in the root directory.
The current structure separates:

- `auctionmaster/` for application code
- `scripts/` for operational and recovery workflows
- `docs/` for project memory and team handoff
- root wrappers for backward compatibility

## Quick Start

1. Create a Python environment.
2. Install dependencies.
3. Copy `.env.example` to `.env` and set the API key.
4. Run the environment doctor.

```bash
python -m venv .venv
.venv\\Scripts\\activate
pip install -r requirements.txt
copy .env.example .env
python main.py doctor
```

`auctionmaster.config` auto-loads `.env` from the repository root, so CLI commands, scripts, and the Streamlit app all share the same runtime settings.

## Common Commands

CLI:

```bash
python main.py doctor
python main.py stats
python main.py build --start 20250101 --end 20250131 --enrich
python main.py train --filter-region Gyeonggi
python main.py recommend --notice-json sample_notice.json
python -m unittest tests.test_foundation_smoke -v
python -m unittest tests.test_ingest_db_smoke -v
```

Streamlit:

```bash
streamlit run app.py
```

Operational scripts:

```bash
python scripts/auto_collector.py
python scripts/enrich_est_price.py
python scripts/enrich_base_amount.py
python scripts/supplement_enrich.py
```

## Documentation Index

- [Repo Guide](docs/REPO_GUIDE.md)
- [Glossary](docs/GLOSSARY.md)
- [Roadmap](docs/ROADMAP.md)
- [Status](docs/STATUS.md)
- [Claude Handoff](docs/handoffs/CLAUDE_HANDOFF.md)
- [Codex Handoff](docs/handoffs/CODEX_HANDOFF.md)
- [Agent Collaboration Rules](AGENTS.md)

## Operating Principles

- keep secrets out of source files
- keep the G2B API key in `.env`, not in code or shell history
- treat recommendation quality as an operations problem, not just a modeling problem
- preserve reproducibility for every data and model run
- update docs when structure, workflow, or assumptions change
