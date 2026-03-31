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

### My Bids

The operator-managed table that stores manually tracked bid decisions and outcomes.
