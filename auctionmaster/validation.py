"""Retrospective validation and calibration reporting for AuctionMaster."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

from auctionmaster.config import DEFAULT_TICK_UNIT, MODEL_PATH
from auctionmaster.db import fetch_training_data, get_latest_train_run
from auctionmaster.features import build_feature_matrix, prepare_features
from auctionmaster.recommend import backtest_single, reload_model

logger = logging.getLogger(__name__)


def _normalize_lower_rate(value: Any) -> float:
    """Normalize a lower-rate value into a 0..1 ratio."""
    if value is None:
        return 0.0
    parsed = float(value)
    return parsed / 100.0 if parsed > 1.0 else parsed


def _choose_effective_filters(
    explicit_regions: Optional[list[str]],
    explicit_work_types: Optional[list[str]],
    explicit_date_start: Optional[str],
    explicit_date_end: Optional[str],
    latest_train_run: Optional[dict],
    bundle: dict,
) -> tuple[list[str], list[str], Optional[str], Optional[str], str]:
    """Resolve validation filters, preferring explicit values over train metadata."""
    if explicit_regions or explicit_work_types or explicit_date_start or explicit_date_end:
        return (
            explicit_regions or [],
            explicit_work_types or [],
            explicit_date_start,
            explicit_date_end,
            "explicit",
        )

    if latest_train_run:
        return (
            latest_train_run.get("filter_regions", []) or [],
            latest_train_run.get("filter_work_types", []) or [],
            latest_train_run.get("date_start"),
            latest_train_run.get("date_end"),
            "latest_train_run",
        )

    return (
        bundle.get("filter_regions", []) or [],
        bundle.get("filter_work_types", []) or [],
        bundle.get("date_start"),
        bundle.get("date_end"),
        "model_bundle",
    )


def _rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Compute root mean squared error."""
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))


def _mae(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Compute mean absolute error."""
    return float(np.mean(np.abs(y_true - y_pred)))


def _summarize_periods(rows: list[dict]) -> list[dict]:
    """Aggregate retrospective rows into month-level summary buckets."""
    if not rows:
        return []

    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        period = row["period"]
        bucket = grouped.setdefault(
            period,
            {
                "period": period,
                "rows": 0,
                "valid": 0,
                "invalid_below": 0,
                "invalid_above": 0,
                "est_price_abs_error_sum": 0.0,
            },
        )
        bucket["rows"] += 1
        bucket["valid"] += 1 if row["is_valid"] else 0
        bucket["invalid_below"] += 1 if row["invalid_below"] else 0
        bucket["invalid_above"] += 1 if row["invalid_above"] else 0
        bucket["est_price_abs_error_sum"] += abs(row["est_price_error_pct"])

    summary: list[dict] = []
    for period in sorted(grouped):
        bucket = grouped[period]
        rows_count = bucket["rows"]
        summary.append(
            {
                "period": period,
                "rows": rows_count,
                "valid_rate": float(bucket["valid"] / rows_count),
                "invalid_below_rate": float(bucket["invalid_below"] / rows_count),
                "invalid_above_rate": float(bucket["invalid_above"] / rows_count),
                "est_price_abs_error_pct_mae": float(bucket["est_price_abs_error_sum"] / rows_count),
            }
        )
    return summary


def _format_drift_display(value: float, style: str) -> str:
    """Format a drift metric for CLI/UI display."""
    if style == "ratio_pct":
        return f"{value * 100:.2f}%"
    if style == "pct_points":
        return f"{value:.2f}%"
    return f"{value:.4f}"


def _classify_drift_severity(
    delta: float,
    *,
    larger_is_worse: bool,
    watch_threshold: float,
    alert_threshold: float,
) -> str:
    """Classify a metric delta into stable/watch/alert severity."""
    worse_change = delta if larger_is_worse else -delta
    if worse_change >= alert_threshold:
        return "alert"
    if worse_change >= watch_threshold:
        return "watch"
    return "stable"


def _summarize_monthly_drift(periods: list[dict]) -> dict[str, Any]:
    """Compare the latest month against a short rolling baseline."""
    if len(periods) < 2:
        latest_period = periods[-1]["period"] if periods else None
        return {
            "status": "insufficient_history",
            "latest_period": latest_period,
            "baseline_periods": [],
            "periods_considered": len(periods),
            "signals": [],
            "reason": "Need at least two monthly buckets to evaluate drift.",
        }

    baseline_periods = periods[:-1][-3:]
    latest_period = periods[-1]
    signal_specs = [
        {
            "metric": "valid_rate",
            "label": "Valid rate",
            "style": "ratio_pct",
            "larger_is_worse": False,
            "watch_threshold": 0.03,
            "alert_threshold": 0.08,
        },
        {
            "metric": "invalid_below_rate",
            "label": "Invalid below",
            "style": "ratio_pct",
            "larger_is_worse": True,
            "watch_threshold": 0.02,
            "alert_threshold": 0.05,
        },
        {
            "metric": "invalid_above_rate",
            "label": "Invalid above",
            "style": "ratio_pct",
            "larger_is_worse": True,
            "watch_threshold": 0.02,
            "alert_threshold": 0.05,
        },
        {
            "metric": "est_price_abs_error_pct_mae",
            "label": "Est abs err pct MAE",
            "style": "pct_points",
            "larger_is_worse": True,
            "watch_threshold": 0.5,
            "alert_threshold": 1.5,
        },
    ]

    signals: list[dict[str, Any]] = []
    severity_rank = {"stable": 0, "watch": 1, "alert": 2}
    overall_status = "stable"

    for spec in signal_specs:
        baseline_value = float(np.mean([period[spec["metric"]] for period in baseline_periods]))
        latest_value = float(latest_period[spec["metric"]])
        delta = latest_value - baseline_value
        severity = _classify_drift_severity(
            delta,
            larger_is_worse=spec["larger_is_worse"],
            watch_threshold=spec["watch_threshold"],
            alert_threshold=spec["alert_threshold"],
        )
        if severity_rank[severity] > severity_rank[overall_status]:
            overall_status = severity
        signals.append(
            {
                "metric": spec["metric"],
                "label": spec["label"],
                "severity": severity,
                "latest": latest_value,
                "baseline": baseline_value,
                "delta": delta,
                "latest_display": _format_drift_display(latest_value, spec["style"]),
                "baseline_display": _format_drift_display(baseline_value, spec["style"]),
                "delta_display": (
                    f"{delta * 100:+.2f}%"
                    if spec["style"] == "ratio_pct"
                    else f"{delta:+.2f}%"
                ),
            }
        )

    return {
        "status": overall_status,
        "latest_period": latest_period["period"],
        "baseline_periods": [period["period"] for period in baseline_periods],
        "periods_considered": len(periods),
        "signals": signals,
    }


def build_validation_report(
    conn,
    model_path: str = MODEL_PATH,
    filter_regions: Optional[list[str]] = None,
    filter_work_types: Optional[list[str]] = None,
    date_start: Optional[str] = None,
    date_end: Optional[str] = None,
    max_rows: int = 50,
    tick: int = DEFAULT_TICK_UNIT,
    n_mc_samples: int = 1000,
) -> dict[str, Any]:
    """Build a first-pass calibration and retrospective validation report."""
    latest_train_run = get_latest_train_run(conn)
    bundle = reload_model(model_path)

    effective_regions, effective_work_types, effective_date_start, effective_date_end, filter_source = (
        _choose_effective_filters(
            filter_regions,
            filter_work_types,
            date_start,
            date_end,
            latest_train_run,
            bundle,
        )
    )

    records = fetch_training_data(
        conn,
        filter_regions=effective_regions or None,
        filter_work_types=effective_work_types or None,
        date_start=effective_date_start,
        date_end=effective_date_end,
    )

    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": {
            "path": str(Path(model_path)),
            "train_date": bundle.get("train_date"),
            "quantiles": bundle.get("quantiles", []),
            "bundle_filter_regions": bundle.get("filter_regions", []),
            "bundle_filter_work_types": bundle.get("filter_work_types", []),
        },
        "scope": {
            "filter_source": filter_source,
            "filter_regions": effective_regions,
            "filter_work_types": effective_work_types,
            "date_start": effective_date_start,
            "date_end": effective_date_end,
            "raw_rows": len(records),
            "prepared_rows": 0,
            "evaluated_rows": 0,
            "max_rows": max_rows,
            "sampled": False,
        },
        "calibration": {},
        "errors": {},
        "backtest": {},
        "periods": [],
        "drift_summary": {
            "status": "insufficient_history",
            "latest_period": None,
            "baseline_periods": [],
            "periods_considered": 0,
            "signals": [],
            "reason": "Need at least two monthly buckets to evaluate drift.",
        },
        "recent_train_run": latest_train_run,
        "warnings": [],
    }

    if not records:
        report["warnings"].append("No validation rows matched the requested scope.")
        return report

    df_raw = pd.DataFrame(records)
    df_prepared = prepare_features(df_raw, for_training=True)
    report["scope"]["prepared_rows"] = int(len(df_prepared))

    if df_prepared.empty:
        report["warnings"].append("Rows were loaded, but none remained after feature preparation.")
        return report

    df_eval = df_prepared.sort_values("_dt", na_position="first").reset_index(drop=True)
    if max_rows > 0 and len(df_eval) > max_rows:
        df_eval = df_eval.tail(max_rows).reset_index(drop=True)
        report["scope"]["sampled"] = True
    report["scope"]["evaluated_rows"] = int(len(df_eval))

    feature_matrix = build_feature_matrix(df_eval, bundle["encoders"], fit=False)
    quantiles = sorted(bundle["models"])
    predictions = {
        quantile: bundle["models"][quantile].predict(feature_matrix)
        for quantile in quantiles
    }

    y_true = df_eval["P_ratio"].to_numpy(dtype=float)
    q20_pred = predictions.get(0.2, predictions[quantiles[0]])
    q50_pred = predictions.get(0.5, predictions[quantiles[len(quantiles) // 2]])
    q80_pred = predictions.get(0.8, predictions[quantiles[-1]])
    q20_pred = np.minimum(q20_pred, q50_pred)
    q80_pred = np.maximum(q50_pred, q80_pred)

    report["calibration"] = {
        "q20_coverage": float(np.mean(y_true <= q20_pred)),
        "q50_coverage": float(np.mean(y_true <= q50_pred)),
        "q80_coverage": float(np.mean(y_true <= q80_pred)),
        "interval_20_80_coverage": float(np.mean((y_true >= q20_pred) & (y_true <= q80_pred))),
    }

    est_pred = q50_pred * df_eval["base_amount"].to_numpy(dtype=float)
    est_true = df_eval["est_price"].to_numpy(dtype=float)
    report["errors"] = {
        "p_ratio_mae": _mae(y_true, q50_pred),
        "p_ratio_rmse": _rmse(y_true, q50_pred),
        "est_price_mae": _mae(est_true, est_pred),
        "est_price_rmse": _rmse(est_true, est_pred),
    }

    row_results: list[dict[str, Any]] = []
    for _, row in df_eval.iterrows():
        lower_rate = _normalize_lower_rate(row.get("lower_rate")) or bundle.get("lower_rate", 0.0)
        if lower_rate <= 0:
            lower_rate = _normalize_lower_rate(row.get("lower_rate")) or 0.89745

        notice = {
            "notice_no": row.get("notice_no"),
            "notice_ord": row.get("notice_ord"),
            "notice_name": row.get("notice_name"),
            "org_name": row.get("org_name"),
            "region": row.get("region"),
            "work_type": row.get("work_type"),
            "base_amount": float(row.get("base_amount")),
            "open_datetime": row.get("open_datetime"),
            "lower_rate": lower_rate,
        }
        retrospective = backtest_single(
            notice=notice,
            actual_est_price=float(row["est_price"]),
            lower_rate=lower_rate,
            tick=tick,
            model_path=model_path,
            n_mc_samples=n_mc_samples,
        )

        actual_est = float(row["est_price"])
        actual_lower = float(retrospective["actual_lower"])
        bid = float(retrospective["bid_recommended"])
        row_results.append(
            {
                "period": row["_dt"].strftime("%Y-%m") if pd.notna(row["_dt"]) else "__UNKNOWN__",
                "is_valid": bool(retrospective["is_valid"]),
                "invalid_below": bid < actual_lower,
                "invalid_above": bid > actual_est,
                "est_price_error_pct": float(retrospective["est_price_error_pct"]),
                "bid_vs_actual_lower_diff": float(retrospective["bid_vs_actual_lower_diff"]),
                "mc_valid": float(retrospective["mc_p_valid"]),
            }
        )

    valid_count = sum(1 for row in row_results if row["is_valid"])
    invalid_below = sum(1 for row in row_results if row["invalid_below"])
    invalid_above = sum(1 for row in row_results if row["invalid_above"])
    row_count = len(row_results)
    report["backtest"] = {
        "rows": row_count,
        "valid_rate": float(valid_count / row_count) if row_count else 0.0,
        "invalid_below_rate": float(invalid_below / row_count) if row_count else 0.0,
        "invalid_above_rate": float(invalid_above / row_count) if row_count else 0.0,
        "avg_bid_vs_actual_lower_diff": float(
            np.mean([row["bid_vs_actual_lower_diff"] for row in row_results])
        )
        if row_results
        else 0.0,
        "avg_mc_valid_probability": float(np.mean([row["mc_valid"] for row in row_results]))
        if row_results
        else 0.0,
        "est_price_abs_error_pct_mae": float(
            np.mean([abs(row["est_price_error_pct"]) for row in row_results])
        )
        if row_results
        else 0.0,
    }
    report["periods"] = _summarize_periods(row_results)
    report["drift_summary"] = _summarize_monthly_drift(report["periods"])

    if report["scope"]["sampled"]:
        report["warnings"].append(
            f"Validation was sampled to the most recent {report['scope']['evaluated_rows']} rows."
        )
    if latest_train_run is None:
        report["warnings"].append("No persisted train metadata was found; scope defaults came from the model bundle.")
    if report["scope"]["evaluated_rows"] < 20:
        report["warnings"].append("Validation row count is small; calibration and backtest signals may be noisy.")

    logger.info(
        "Built validation report: raw_rows=%d evaluated_rows=%d valid_rate=%.2f%%",
        report["scope"]["raw_rows"],
        report["scope"]["evaluated_rows"],
        report["backtest"].get("valid_rate", 0.0) * 100,
    )
    return report
