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
  quality.py
  recommend.py
  reporting.py
  train.py
  validation.py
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
  test_api_client_smoke.py
  test_cli_commands_smoke.py
  test_foundation_smoke.py
  test_ingest_db_smoke.py
  test_quality_report_smoke.py
  test_report_history_smoke.py
  test_run_metadata_smoke.py
  test_scripts_smoke.py
  test_train_cli_smoke.py
  test_ui_reports_smoke.py
  test_validation_report_smoke.py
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
python main.py quality-report
python main.py quality-report --save
python main.py quality-report --compare-snapshot-id 3
python main.py validation-report
python main.py validation-report --save
python main.py validation-report --compare-snapshot-id 7
python main.py validation-trend
python main.py report-history --type all
python main.py snapshot-compare --type quality --current-id 4 --previous-id 2
python main.py run-history --type all
python main.py stats
python main.py build --start 20250101 --end 20250131 --enrich
python main.py train --filter-region Gyeonggi
python main.py recommend --notice-json sample_notice.json
python -m unittest tests.test_foundation_smoke tests.test_ingest_db_smoke tests.test_api_client_smoke tests.test_train_cli_smoke tests.test_cli_commands_smoke tests.test_scripts_smoke tests.test_quality_report_smoke tests.test_run_metadata_smoke tests.test_validation_report_smoke tests.test_report_history_smoke tests.test_ui_reports_smoke -v
```

Streamlit:

```bash
streamlit run app.py
```

The Streamlit operator app now includes:

- `Overview` for workspace and data snapshot checks
- `Recommend` for single-notice bid generation
- `Bid Log` for manual decision tracking
- `Reports` for quality and validation snapshots, monthly drift review, saved validation trend review, latest or selected-snapshot comparison, saved history, saved-snapshot pair comparison, and build/train run history
- `Docs` for repository memory files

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
