# Glossary

## Domain Terms

### Base Amount

The public base amount for a tender.
This is a core input used to normalize prices.

### Estimated Price

The estimated internal reference price used for downstream price reasoning.

### Lower Rate

The minimum allowable bid rate threshold.
In practice this is used to prevent bids from falling below the valid lower bound.

### Win Bid

The final winning bid amount for a completed tender.

### Reserve Price

One of the reserve price values associated with a tender.
Some workflows collect multiple reserve price records per notice.

### Open Result

Tender opening result data from the G2B API.

## Modeling Terms

### `P_ratio`

Defined in this repository as:

```text
P_ratio = est_price / base_amount
```

This is the current main target variable for training.

### Quantile Regression

The training approach used to estimate several points of the `P_ratio` distribution, such as Q0.2, Q0.5, and Q0.8.

### Safety Margin

An adjustment derived from residual behavior to make recommendations more conservative.

### Monte Carlo Risk

The simulation-based estimate of recommendation validity, lower-bound failure, and price-overrun risk.

### Valid Bid

A bid that is both:

- above the lower bound
- below the estimated or simulated target price

## Operating Terms

### `.env`

Local environment file for runtime secrets and machine-specific paths.
AuctionMaster auto-loads this file from the repository root.

### Build

Collect and normalize tender data into the SQLite database.

### Train

Fit the model bundle and save it to disk.

### Recommend

Run the model and recommendation rules for a single notice payload.

### Doctor

CLI environment check that reports whether the API key, DB file, model file, and core dependencies are available.

### Quality Report

CLI and module-level summary of database completeness, training readiness, and anomaly counts.

### Validation Report

Retrospective calibration and backtest summary built from the current model bundle and historical rows.

### Monthly Drift Summary

A month-over-month validation view that compares the latest period against a short rolling baseline.
This is used to spot worsening valid-rate, invalid-rate, or estimation-error patterns before changing model policy.

### Report Snapshot

Saved copy of a generated quality or validation report, stored in SQLite for later comparison.

### Build Run Metadata

Persisted summary of one collection run, including date range, row counts, outcome status, and post-run DB totals.

### Train Run Metadata

Persisted summary of one training run, including filters, row counts, holdout metrics, safety margin, and outcome status.

### Calibration Coverage

The share of historical rows whose true `P_ratio` falls below a predicted quantile or within a predicted interval.

### Backtest

Replay-style evaluation that compares the recommended bid against historical lower-limit and estimated-price outcomes.

### Report History

The ordered set of saved quality and validation snapshots used to compare operational state across runs.

### Report Comparison

The diff view between the current quality or validation report and the latest saved snapshot of the same type.
This now also supports comparing against a selected saved snapshot by ID.

### Snapshot Pair Comparison

The diff view between two already-saved snapshots of the same report type, without regenerating a current report first.

### Validation Snapshot Trend

A saved-history trend summary built from validation snapshots over time.
This complements month-bucket drift by showing whether saved validation outputs are improving or degrading across runs.

### Run History

The ordered list of persisted build and train executions, available in both Streamlit and the `run-history` CLI command.

### Run History

The ordered log of build and train executions, including status, timing, filters, and result metrics.

### My Bids

The operator-managed table that stores manually tracked bid decisions and outcomes.
