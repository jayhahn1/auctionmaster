"""Report snapshot comparison helpers for AuctionMaster."""

from __future__ import annotations

from typing import Any


QUALITY_COMPARISON_SPECS = (
    {"path": "totals.tenders", "label": "Tenders", "multiplier": 1.0, "decimals": 0, "suffix": ""},
    {
        "path": "training.ready_rows",
        "label": "Training-ready rows",
        "multiplier": 1.0,
        "decimals": 0,
        "suffix": "",
    },
    {
        "path": "training.ready_pct",
        "label": "Training-ready pct",
        "multiplier": 1.0,
        "decimals": 2,
        "suffix": "%",
    },
    {
        "path": "reserve_prices.covered_pct",
        "label": "Reserve covered pct",
        "multiplier": 1.0,
        "decimals": 2,
        "suffix": "%",
    },
    {
        "path": "anomalies.p_ratio_out_of_range",
        "label": "P_ratio anomalies",
        "multiplier": 1.0,
        "decimals": 0,
        "suffix": "",
    },
    {
        "path": "anomalies.lower_rate_out_of_range",
        "label": "Lower-rate anomalies",
        "multiplier": 1.0,
        "decimals": 0,
        "suffix": "",
    },
)


VALIDATION_COMPARISON_SPECS = (
    {
        "path": "scope.evaluated_rows",
        "label": "Evaluated rows",
        "multiplier": 1.0,
        "decimals": 0,
        "suffix": "",
    },
    {
        "path": "calibration.q50_coverage",
        "label": "Q50 coverage",
        "multiplier": 100.0,
        "decimals": 2,
        "suffix": "%",
    },
    {
        "path": "calibration.interval_20_80_coverage",
        "label": "20-80 interval coverage",
        "multiplier": 100.0,
        "decimals": 2,
        "suffix": "%",
    },
    {
        "path": "backtest.valid_rate",
        "label": "Valid rate",
        "multiplier": 100.0,
        "decimals": 2,
        "suffix": "%",
    },
    {
        "path": "backtest.avg_mc_valid_probability",
        "label": "Avg MC valid probability",
        "multiplier": 100.0,
        "decimals": 2,
        "suffix": "%",
    },
    {
        "path": "errors.p_ratio_mae",
        "label": "P_ratio MAE",
        "multiplier": 1.0,
        "decimals": 6,
        "suffix": "",
    },
    {
        "path": "backtest.est_price_abs_error_pct_mae",
        "label": "Est abs err pct MAE",
        "multiplier": 1.0,
        "decimals": 2,
        "suffix": "%",
    },
)


VALIDATION_TREND_SPECS = (
    {
        "key": "valid_rate",
        "label": "Valid rate",
        "multiplier": 100.0,
        "decimals": 2,
        "suffix": "%",
        "larger_is_worse": False,
        "watch_threshold": 0.03,
        "alert_threshold": 0.08,
    },
    {
        "key": "q50_coverage",
        "label": "Q50 coverage",
        "multiplier": 100.0,
        "decimals": 2,
        "suffix": "%",
        "larger_is_worse": False,
        "watch_threshold": 0.03,
        "alert_threshold": 0.08,
    },
    {
        "key": "interval_20_80_coverage",
        "label": "20-80 interval coverage",
        "multiplier": 100.0,
        "decimals": 2,
        "suffix": "%",
        "larger_is_worse": False,
        "watch_threshold": 0.05,
        "alert_threshold": 0.12,
    },
    {
        "key": "p_ratio_mae",
        "label": "P_ratio MAE",
        "multiplier": 1.0,
        "decimals": 6,
        "suffix": "",
        "larger_is_worse": True,
        "watch_threshold": 0.002,
        "alert_threshold": 0.005,
    },
    {
        "key": "warning_count",
        "label": "Warning count",
        "multiplier": 1.0,
        "decimals": 0,
        "suffix": "",
        "larger_is_worse": True,
        "watch_threshold": 1.0,
        "alert_threshold": 3.0,
    },
)


def _get_nested(payload: dict[str, Any], path: str) -> Any:
    """Resolve a dotted path from a nested dictionary payload."""
    current: Any = payload
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def _format_metric(value: Any, multiplier: float, decimals: int, suffix: str) -> str:
    """Format a metric value for display in text and UI tables."""
    if value is None:
        return "-"

    scaled = float(value) * multiplier
    if decimals == 0:
        number = f"{scaled:,.0f}"
    else:
        number = f"{scaled:,.{decimals}f}"
    return f"{number}{suffix}"


def _format_delta(delta: Any, multiplier: float, decimals: int, suffix: str) -> str:
    """Format a delta metric value with explicit sign."""
    if delta is None:
        return "-"

    scaled = float(delta) * multiplier
    if decimals == 0:
        number = f"{scaled:+,.0f}"
    else:
        number = f"{scaled:+,.{decimals}f}"
    return f"{number}{suffix}"


def _classify_trend_severity(
    delta: float,
    *,
    larger_is_worse: bool,
    watch_threshold: float,
    alert_threshold: float,
) -> str:
    """Classify a trend delta as stable/watch/alert."""
    worse_change = delta if larger_is_worse else -delta
    if worse_change >= alert_threshold:
        return "alert"
    if worse_change >= watch_threshold:
        return "watch"
    return "stable"


def build_report_comparison(
    report_type: str,
    current_report: dict[str, Any],
    previous_snapshot: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Compare the current report output against the latest saved snapshot."""
    if previous_snapshot is None:
        return None

    previous_report = previous_snapshot.get("report") or {}
    if not isinstance(previous_report, dict) or not previous_report:
        return None

    if report_type == "quality":
        specs = QUALITY_COMPARISON_SPECS
    elif report_type == "validation":
        specs = VALIDATION_COMPARISON_SPECS
    else:
        raise ValueError(f"Unsupported report comparison type: {report_type}")

    metrics: list[dict[str, Any]] = []
    for spec in specs:
        current_value = _get_nested(current_report, spec["path"])
        previous_value = _get_nested(previous_report, spec["path"])
        delta = None
        if current_value is not None and previous_value is not None:
            delta = float(current_value) - float(previous_value)
        metrics.append(
            {
                "path": spec["path"],
                "label": spec["label"],
                "current": current_value,
                "previous": previous_value,
                "delta": delta,
                "current_display": _format_metric(
                    current_value,
                    spec["multiplier"],
                    spec["decimals"],
                    spec["suffix"],
                ),
                "previous_display": _format_metric(
                    previous_value,
                    spec["multiplier"],
                    spec["decimals"],
                    spec["suffix"],
                ),
                "delta_display": _format_delta(
                    delta,
                    spec["multiplier"],
                    spec["decimals"],
                    spec["suffix"],
                ),
            }
        )

    current_warning_count = len(current_report.get("warnings", []))
    previous_warning_count = len(previous_report.get("warnings", []))
    return {
        "report_type": report_type,
        "previous_snapshot_id": previous_snapshot.get("id"),
        "previous_generated_at": previous_snapshot.get("generated_at") or previous_snapshot.get("created_at"),
        "previous_label": previous_snapshot.get("label"),
        "warning_count_current": current_warning_count,
        "warning_count_previous": previous_warning_count,
        "warning_delta": current_warning_count - previous_warning_count,
        "warning_delta_display": f"{current_warning_count - previous_warning_count:+d}",
        "metrics": metrics,
    }


def build_snapshot_pair_comparison(
    report_type: str,
    current_snapshot: dict[str, Any] | None,
    previous_snapshot: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Compare one saved snapshot against another saved snapshot."""
    if current_snapshot is None or previous_snapshot is None:
        return None

    current_report = current_snapshot.get("report") or {}
    if not isinstance(current_report, dict) or not current_report:
        return None

    comparison = build_report_comparison(report_type, current_report, previous_snapshot)
    if comparison is None:
        return None

    comparison["current_snapshot_id"] = current_snapshot.get("id")
    comparison["current_generated_at"] = current_snapshot.get("generated_at") or current_snapshot.get("created_at")
    comparison["current_label"] = current_snapshot.get("label")
    return comparison


def build_validation_snapshot_trend(snapshots: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize validation snapshot movement across saved history."""
    validation_snapshots = [
        snapshot for snapshot in snapshots if snapshot.get("report_type") == "validation"
    ]
    ordered = list(reversed(validation_snapshots))

    history: list[dict[str, Any]] = []
    for snapshot in ordered:
        summary = snapshot.get("summary", {}) or {}
        history.append(
            {
                "snapshot_id": snapshot.get("id"),
                "generated_at": snapshot.get("generated_at") or snapshot.get("created_at"),
                "label": snapshot.get("label"),
                "evaluated_rows": summary.get("evaluated_rows", 0),
                "valid_rate_pct": _format_metric(summary.get("valid_rate"), 100.0, 2, "%"),
                "q50_coverage_pct": _format_metric(summary.get("q50_coverage"), 100.0, 2, "%"),
                "interval_20_80_coverage_pct": _format_metric(
                    summary.get("interval_20_80_coverage"),
                    100.0,
                    2,
                    "%",
                ),
                "p_ratio_mae": _format_metric(summary.get("p_ratio_mae"), 1.0, 6, ""),
                "warning_count": summary.get("warning_count", 0),
            }
        )

    if len(ordered) < 2:
        latest_snapshot = ordered[-1] if ordered else None
        return {
            "status": "insufficient_history",
            "latest_snapshot_id": latest_snapshot.get("id") if latest_snapshot else None,
            "latest_generated_at": (
                latest_snapshot.get("generated_at") or latest_snapshot.get("created_at")
                if latest_snapshot
                else None
            ),
            "latest_label": latest_snapshot.get("label") if latest_snapshot else None,
            "baseline_snapshot_ids": [],
            "snapshots_considered": len(ordered),
            "signals": [],
            "history": history,
            "reason": "Need at least two saved validation snapshots to evaluate trend.",
        }

    latest_snapshot = ordered[-1]
    baseline_snapshots = ordered[:-1][-3:]
    severity_rank = {"stable": 0, "watch": 1, "alert": 2}
    overall_status = "stable"
    signals: list[dict[str, Any]] = []

    for spec in VALIDATION_TREND_SPECS:
        baseline_values = []
        for snapshot in baseline_snapshots:
            summary = snapshot.get("summary", {}) or {}
            value = summary.get(spec["key"])
            if value is not None:
                baseline_values.append(float(value))
        latest_value_raw = (latest_snapshot.get("summary", {}) or {}).get(spec["key"])
        if not baseline_values or latest_value_raw is None:
            continue

        baseline_value = sum(baseline_values) / len(baseline_values)
        latest_value = float(latest_value_raw)
        delta = latest_value - baseline_value
        severity = _classify_trend_severity(
            delta,
            larger_is_worse=spec["larger_is_worse"],
            watch_threshold=spec["watch_threshold"],
            alert_threshold=spec["alert_threshold"],
        )
        if severity_rank[severity] > severity_rank[overall_status]:
            overall_status = severity
        signals.append(
            {
                "metric": spec["key"],
                "label": spec["label"],
                "severity": severity,
                "latest": latest_value,
                "baseline": baseline_value,
                "delta": delta,
                "latest_display": _format_metric(
                    latest_value,
                    spec["multiplier"],
                    spec["decimals"],
                    spec["suffix"],
                ),
                "baseline_display": _format_metric(
                    baseline_value,
                    spec["multiplier"],
                    spec["decimals"],
                    spec["suffix"],
                ),
                "delta_display": _format_delta(
                    delta,
                    spec["multiplier"],
                    spec["decimals"],
                    spec["suffix"],
                ),
            }
        )

    return {
        "status": overall_status if signals else "insufficient_history",
        "latest_snapshot_id": latest_snapshot.get("id"),
        "latest_generated_at": latest_snapshot.get("generated_at") or latest_snapshot.get("created_at"),
        "latest_label": latest_snapshot.get("label"),
        "baseline_snapshot_ids": [snapshot.get("id") for snapshot in baseline_snapshots],
        "snapshots_considered": len(ordered),
        "signals": signals,
        "history": history,
        "reason": None if signals else "Validation snapshots are missing comparable summary metrics.",
    }
