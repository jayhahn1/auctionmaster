# Roadmap

## Direction

The project is moving from a promising prototype into an operational decision-support product.

This document is intentionally strategic.
Do not use it as the detailed per-step work log.
Use `docs/STATUS.md` for rolling execution updates.

## Phase 1: Stability And Documentation

- complete repository cleanup
- remove hidden assumptions from the root directory
- document commands, file ownership, and operating rules
- make setup reproducible for a new developer

## Phase 2: Data And Validation

- formalize data quality checks
- record build and training metadata
- add time-based validation and drift review
- make recommendation performance measurable

## Phase 3: Modeling Upgrade

- improve categorical handling
- calibrate uncertainty more rigorously
- evolve from pure price prediction to decision-quality optimization
- tune risk controls with backtests

## Phase 4: Productization

- simplify Streamlit operator flows
- strengthen recommendation explainability
- support monitoring, retraining, and comparison in one workflow
- improve handoff quality for multi-agent collaboration

## Phase 5: Closed Loop Operations

- connect recommendations to actual bid outcomes
- track acceptance rate, invalid rate, and post-bid performance
- use real outcomes to refine strategy and model policy

## Current Priority

The current change set has moved into Phase 2 by introducing:

- a repository-native `quality-report` command
- database completeness and anomaly reporting
- persisted build/train run metadata
- a first `validation-report` command for calibration and backtest review
- Streamlit report views for quality and validation snapshots
- persisted report snapshots and a `report-history` command for later comparison
- current-vs-latest snapshot comparison inside both the CLI reports and Streamlit operator UI
- selected-snapshot comparison for quality and validation reports in both CLI and Streamlit
- saved snapshot-to-snapshot comparison for historical operator review
- saved validation-snapshot trend review for operator history analysis
- build/train run-history views inside the Streamlit operator UI
- a first monthly drift summary inside validation reporting
- a terminal-side `run-history` command for operator use outside Streamlit
- smoke coverage for data quality reporting
- a cleaner baseline for later selected-snapshot comparison and deeper drift review

## Tracking Rule

- update this file when priorities, phases, or milestone ordering change
- update `docs/STATUS.md` when a concrete implementation step is completed
