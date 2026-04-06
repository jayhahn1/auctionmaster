"""Streamlit application for AuctionMaster."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from auctionmaster.config import (
    DB_PATH,
    DEFAULT_LOWER_RATE,
    DEFAULT_TICK_UNIT,
    MODEL_PATH,
)
from auctionmaster.db import (
    create_report_snapshot,
    db_session,
    get_db_stats,
    get_latest_report_snapshot,
    get_report_snapshot_by_id,
    get_my_bids,
    init_db,
    init_my_bids,
    list_build_runs,
    list_report_snapshots,
    list_train_runs,
    upsert_my_bid,
)
from auctionmaster.quality import build_quality_report
from auctionmaster.recommend import recommend_bid, reload_model
from auctionmaster.reporting import build_report_comparison
from auctionmaster.reporting import build_snapshot_pair_comparison
from auctionmaster.reporting import build_validation_snapshot_trend
from auctionmaster.validation import build_validation_report


APP_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = APP_ROOT / "docs"
DOC_FILES = [
    APP_ROOT / "README.md",
    APP_ROOT / "AGENTS.md",
    DOCS_DIR / "REPO_GUIDE.md",
    DOCS_DIR / "GLOSSARY.md",
    DOCS_DIR / "ROADMAP.md",
    DOCS_DIR / "STATUS.md",
    DOCS_DIR / "handoffs" / "CODEX_HANDOFF.md",
    DOCS_DIR / "handoffs" / "CLAUDE_HANDOFF.md",
]


def fmt_currency(value: Any) -> str:
    if value in (None, ""):
        return "-"
    try:
        return f"{float(value):,.0f} KRW"
    except (TypeError, ValueError):
        return "-"


def fmt_percent(value: Any, digits: int = 2) -> str:
    if value in (None, ""):
        return "-"
    try:
        return f"{float(value) * 100:.{digits}f}%"
    except (TypeError, ValueError):
        return "-"


def fmt_ratio_percent(value: Any, digits: int = 3) -> str:
    if value in (None, ""):
        return "-"
    try:
        return f"{float(value):.{digits}f}%"
    except (TypeError, ValueError):
        return "-"


def file_status(path_str: str) -> dict[str, Any]:
    path = Path(path_str)
    if not path.exists():
        return {
            "exists": False,
            "path": str(path),
            "size": None,
            "modified_at": None,
        }

    return {
        "exists": True,
        "path": str(path),
        "size": path.stat().st_size,
        "modified_at": datetime.fromtimestamp(path.stat().st_mtime),
    }


def load_db_stats() -> dict[str, Any] | None:
    db_path = Path(DB_PATH)
    if not db_path.exists():
        return None

    with db_session() as conn:
        return get_db_stats(conn)


def load_bid_log() -> pd.DataFrame:
    db_path = Path(DB_PATH)
    if not db_path.exists():
        return pd.DataFrame()

    with db_session() as conn:
        rows = get_my_bids(conn)

    if not rows:
        return pd.DataFrame()

    frame = pd.DataFrame(rows)
    preferred_order = [
        "notice_no",
        "notice_name",
        "org_name",
        "region",
        "work_type",
        "base_amount",
        "lower_rate",
        "my_bid_amount",
        "my_bid_rate",
        "recommended_amt",
        "mc_valid_pct",
        "status",
        "open_datetime",
        "updated_at",
    ]
    columns = [column for column in preferred_order if column in frame.columns]
    remainder = [column for column in frame.columns if column not in columns]
    return frame[columns + remainder]


def load_quality_report(
    db_path: str = DB_PATH,
    min_training_rows: int = 30,
    compare_snapshot_id: int | None = None,
) -> dict[str, Any] | None:
    path = Path(db_path)
    if not path.exists():
        return None

    init_db(db_path)
    with db_session(db_path) as conn:
        report = build_quality_report(conn, min_training_rows=min_training_rows)
        if compare_snapshot_id is not None:
            previous_snapshot = get_report_snapshot_by_id(conn, compare_snapshot_id, report_type="quality")
            report["comparison_mode"] = "selected"
        else:
            previous_snapshot = get_latest_report_snapshot(conn, "quality")
            report["comparison_mode"] = "latest"
        report["comparison"] = build_report_comparison("quality", report, previous_snapshot)
        return report


def load_validation_report(
    db_path: str = DB_PATH,
    model_path: str = MODEL_PATH,
    max_rows: int = 50,
    n_mc_samples: int = 250,
    compare_snapshot_id: int | None = None,
) -> dict[str, Any] | None:
    db_file = Path(db_path)
    model_file = Path(model_path)
    if not db_file.exists() or not model_file.exists():
        return None

    init_db(db_path)
    with db_session(db_path) as conn:
        report = build_validation_report(
            conn,
            model_path=model_path,
            max_rows=max_rows,
            n_mc_samples=n_mc_samples,
        )
        if compare_snapshot_id is not None:
            previous_snapshot = get_report_snapshot_by_id(conn, compare_snapshot_id, report_type="validation")
            report["comparison_mode"] = "selected"
        else:
            previous_snapshot = get_latest_report_snapshot(conn, "validation")
            report["comparison_mode"] = "latest"
        report["comparison"] = build_report_comparison("validation", report, previous_snapshot)
        return report


def save_report_snapshot_from_ui(
    report_type: str,
    report: dict[str, Any],
    params: dict[str, Any],
    db_path: str = DB_PATH,
    model_path: str | None = None,
    label: str | None = None,
) -> int:
    init_db(db_path)
    with db_session(db_path) as conn:
        return create_report_snapshot(
            conn,
            report_type,
            report,
            db_path=db_path,
            model_path=model_path,
            label=label,
            params=params,
        )


def load_report_history(
    report_type: str | None = None,
    limit: int = 10,
    db_path: str = DB_PATH,
) -> pd.DataFrame:
    path = Path(db_path)
    if not path.exists():
        return pd.DataFrame()

    init_db(db_path)
    with db_session(db_path) as conn:
        snapshots = list_report_snapshots(conn, report_type=report_type, limit=limit)

    rows: list[dict[str, Any]] = []
    for snapshot in snapshots:
        summary = snapshot.get("summary", {})
        row: dict[str, Any] = {
            "id": snapshot.get("id"),
            "type": snapshot.get("report_type"),
            "generated_at": snapshot.get("generated_at"),
            "label": snapshot.get("label"),
            "warning_count": summary.get("warning_count", 0),
        }
        if snapshot.get("report_type") == "quality":
            row.update(
                {
                    "tenders": summary.get("tenders", 0),
                    "training_ready_rows": summary.get("training_ready_rows", 0),
                    "anomaly_count": summary.get("anomaly_count", 0),
                    "latest_build_status": summary.get("latest_build_status"),
                    "latest_train_status": summary.get("latest_train_status"),
                }
            )
        elif snapshot.get("report_type") == "validation":
            row.update(
                {
                    "evaluated_rows": summary.get("evaluated_rows", 0),
                    "valid_rate_pct": round(float(summary.get("valid_rate", 0.0)) * 100.0, 2),
                    "q50_coverage_pct": round(float(summary.get("q50_coverage", 0.0)) * 100.0, 2),
                    "interval_20_80_coverage_pct": round(
                        float(summary.get("interval_20_80_coverage", 0.0)) * 100.0,
                        2,
                    ),
                    "p_ratio_mae": summary.get("p_ratio_mae"),
                    "filter_source": summary.get("filter_source"),
                }
            )
        rows.append(row)

    return pd.DataFrame(rows)


def load_build_run_history(
    limit: int = 10,
    db_path: str = DB_PATH,
) -> pd.DataFrame:
    path = Path(db_path)
    if not path.exists():
        return pd.DataFrame()

    init_db(db_path)
    with db_session(db_path) as conn:
        runs = list_build_runs(conn, limit=limit)

    rows: list[dict[str, Any]] = []
    for run in runs:
        rows.append(
            {
                "id": run.get("id"),
                "status": run.get("status"),
                "started_at": run.get("started_at"),
                "completed_at": run.get("completed_at"),
                "start_date": run.get("start_date"),
                "end_date": run.get("end_date"),
                "chunk_days": run.get("chunk_days"),
                "regions": ", ".join(run.get("filter_regions") or []) or "ALL",
                "opening_rows": run.get("opening_rows"),
                "reserve_price_rows": run.get("reserve_price_rows"),
                "award_rows": run.get("award_rows"),
                "notice_rows": run.get("notice_rows"),
                "filtered_out_rows": run.get("filtered_out_rows"),
                "total_tenders_after": run.get("total_tenders_after"),
                "error_message": run.get("error_message"),
            }
        )
    return pd.DataFrame(rows)


def load_train_run_history(
    limit: int = 10,
    db_path: str = DB_PATH,
) -> pd.DataFrame:
    path = Path(db_path)
    if not path.exists():
        return pd.DataFrame()

    init_db(db_path)
    with db_session(db_path) as conn:
        runs = list_train_runs(conn, limit=limit)

    rows: list[dict[str, Any]] = []
    for run in runs:
        rows.append(
            {
                "id": run.get("id"),
                "status": run.get("status"),
                "started_at": run.get("started_at"),
                "completed_at": run.get("completed_at"),
                "regions": ", ".join(run.get("filter_regions") or []) or "ALL",
                "work_types": ", ".join(run.get("filter_work_types") or []) or "ALL",
                "raw_training_rows": run.get("raw_training_rows"),
                "prepared_rows": run.get("prepared_rows"),
                "n_train": run.get("n_train"),
                "n_test": run.get("n_test"),
                "test_mae": run.get("test_mae"),
                "test_rmse": run.get("test_rmse"),
                "sim_valid_rate_pct": (
                    round(float(run.get("sim_valid_rate", 0.0)) * 100.0, 2)
                    if run.get("sim_valid_rate") is not None
                    else None
                ),
                "safety_margin": run.get("safety_margin"),
                "error_message": run.get("error_message"),
            }
        )
    return pd.DataFrame(rows)


def load_report_comparison_rows(report: dict[str, Any] | None) -> pd.DataFrame:
    if not report:
        return pd.DataFrame()

    comparison = report.get("comparison")
    return load_comparison_rows(comparison)


def load_comparison_rows(comparison: dict[str, Any] | None) -> pd.DataFrame:
    if not comparison:
        return pd.DataFrame()

    rows = []
    for metric in comparison.get("metrics", []):
        rows.append(
            {
                "metric": metric.get("label"),
                "previous": metric.get("previous_display"),
                "current": metric.get("current_display"),
                "delta": metric.get("delta_display"),
            }
        )
    return pd.DataFrame(rows)


def load_drift_summary_rows(report: dict[str, Any] | None) -> pd.DataFrame:
    if not report:
        return pd.DataFrame()

    drift_summary = report.get("drift_summary") or {}
    signals = drift_summary.get("signals") or []
    if not signals:
        return pd.DataFrame()

    rows = []
    for signal in signals:
        rows.append(
            {
                "metric": signal.get("label"),
                "baseline": signal.get("baseline_display"),
                "latest": signal.get("latest_display"),
                "delta": signal.get("delta_display"),
                "severity": signal.get("severity"),
            }
        )
    return pd.DataFrame(rows)


def load_snapshot_pair_comparison(
    report_type: str,
    current_snapshot_id: int,
    previous_snapshot_id: int,
    db_path: str = DB_PATH,
) -> dict[str, Any] | None:
    path = Path(db_path)
    if not path.exists():
        return None

    init_db(db_path)
    with db_session(db_path) as conn:
        current_snapshot = get_report_snapshot_by_id(conn, current_snapshot_id, report_type=report_type)
        previous_snapshot = get_report_snapshot_by_id(conn, previous_snapshot_id, report_type=report_type)

    if current_snapshot is None or previous_snapshot is None:
        return None

    comparison = build_snapshot_pair_comparison(report_type, current_snapshot, previous_snapshot)
    if comparison is None:
        return None

    return {
        "report_type": report_type,
        "current_snapshot": current_snapshot,
        "previous_snapshot": previous_snapshot,
        "comparison": comparison,
    }


def load_validation_snapshot_trend(
    limit: int = 10,
    db_path: str = DB_PATH,
) -> dict[str, Any] | None:
    path = Path(db_path)
    if not path.exists():
        return None

    init_db(db_path)
    with db_session(db_path) as conn:
        snapshots = list_report_snapshots(conn, report_type="validation", limit=limit)

    return build_validation_snapshot_trend(snapshots)


def load_validation_snapshot_trend_rows(trend: dict[str, Any] | None) -> pd.DataFrame:
    if not trend:
        return pd.DataFrame()

    rows = []
    for signal in trend.get("signals", []):
        rows.append(
            {
                "metric": signal.get("label"),
                "baseline": signal.get("baseline_display"),
                "latest": signal.get("latest_display"),
                "delta": signal.get("delta_display"),
                "severity": signal.get("severity"),
            }
        )
    return pd.DataFrame(rows)


def default_notice() -> dict[str, Any]:
    return {
        "notice_no": "LIVE-DEMO-001",
        "notice_name": "Regional landscape construction",
        "org_name": "Sample City Office",
        "region": "Gyeonggi",
        "work_type": "Landscape construction",
        "base_amount": 100_000_000,
        "open_datetime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def render_header() -> None:
    st.title("AuctionMaster")
    st.caption(
        "Tender data collection, price distribution modeling, and bid recommendation in one workspace."
    )


def render_sidebar() -> None:
    st.sidebar.header("Workspace")

    db_info = file_status(DB_PATH)
    model_info = file_status(MODEL_PATH)

    st.sidebar.write("DB file")
    st.sidebar.code(db_info["path"], language="text")
    st.sidebar.write("Status: " + ("ready" if db_info["exists"] else "missing"))

    st.sidebar.write("Model file")
    st.sidebar.code(model_info["path"], language="text")
    st.sidebar.write("Status: " + ("ready" if model_info["exists"] else "missing"))

    if st.sidebar.button("Initialize DB", width="stretch"):
        init_db()
        init_my_bids()
        st.sidebar.success("Database schema initialized.")

    if st.sidebar.button("Reload model bundle", width="stretch"):
        try:
            reload_model()
            st.sidebar.success("Model bundle reloaded.")
        except FileNotFoundError as exc:
            st.sidebar.error(str(exc))


def render_overview() -> None:
    st.subheader("Overview")

    db_info = file_status(DB_PATH)
    model_info = file_status(MODEL_PATH)
    stats = load_db_stats()

    left, middle, right = st.columns(3)
    left.metric("DB file", "Ready" if db_info["exists"] else "Missing")
    middle.metric("Model file", "Ready" if model_info["exists"] else "Missing")
    right.metric("Bid log", len(load_bid_log()))

    with st.expander("Storage details", expanded=True):
        storage_rows = [
            {
                "asset": "SQLite DB",
                "path": db_info["path"],
                "exists": db_info["exists"],
                "size_bytes": db_info["size"],
                "modified_at": db_info["modified_at"],
            },
            {
                "asset": "Model bundle",
                "path": model_info["path"],
                "exists": model_info["exists"],
                "size_bytes": model_info["size"],
                "modified_at": model_info["modified_at"],
            },
        ]
        st.dataframe(pd.DataFrame(storage_rows), width="stretch", hide_index=True)

    st.markdown("### Training data snapshot")
    if stats is None:
        st.info("No database file found yet. Run collection/build first or initialize the DB from the sidebar.")
        return

    cols = st.columns(5)
    cols[0].metric("Total tenders", f"{stats['total_tenders']:,}")
    cols[1].metric("With est. price", f"{stats['tenders_with_est_price']:,}")
    cols[2].metric("With win bid", f"{stats['tenders_with_win_bid']:,}")
    cols[3].metric("Reserve prices", f"{stats['total_reserve_prices']:,}")
    cols[4].metric("Date range", "Loaded")

    st.write(
        {
            "open_datetime_min": stats.get("open_dt_min"),
            "open_datetime_max": stats.get("open_dt_max"),
        }
    )


def render_recommendation() -> None:
    st.subheader("Recommend Bid")
    st.caption("Use a single tender record to generate a risk-aware bid recommendation.")

    seed = default_notice()

    with st.form("recommend_form", clear_on_submit=False):
        c1, c2 = st.columns(2)
        notice_no = c1.text_input("Notice number", value=seed["notice_no"])
        notice_name = c2.text_input("Notice name", value=seed["notice_name"])

        c3, c4 = st.columns(2)
        org_name = c3.text_input("Organization", value=seed["org_name"])
        region = c4.text_input("Region", value=seed["region"])

        c5, c6 = st.columns(2)
        work_type = c5.text_input("Work type", value=seed["work_type"])
        open_datetime = c6.text_input("Open datetime", value=seed["open_datetime"])

        c7, c8, c9 = st.columns(3)
        base_amount = c7.number_input(
            "Base amount",
            min_value=0.0,
            value=float(seed["base_amount"]),
            step=1_000_000.0,
            format="%.0f",
        )
        lower_rate_percent = c8.number_input(
            "Lower rate (%)",
            min_value=0.0,
            max_value=100.0,
            value=float(DEFAULT_LOWER_RATE * 100),
            step=0.001,
            format="%.3f",
        )
        tick = c9.number_input(
            "Tick size",
            min_value=1,
            value=int(DEFAULT_TICK_UNIT),
            step=1,
        )

        submitted = st.form_submit_button("Generate recommendation", width="stretch")

    if not submitted:
        return

    notice = {
        "notice_no": notice_no.strip() or seed["notice_no"],
        "notice_name": notice_name.strip(),
        "org_name": org_name.strip() or "__UNKNOWN__",
        "region": region.strip() or "__UNKNOWN__",
        "work_type": work_type.strip() or "__UNKNOWN__",
        "base_amount": float(base_amount),
        "open_datetime": open_datetime.strip(),
        "lower_rate": float(lower_rate_percent),
    }

    try:
        result = recommend_bid(
            notice=notice,
            lower_rate=float(lower_rate_percent) / 100.0,
            tick=int(tick),
        )
    except Exception as exc:
        st.error(str(exc))
        return

    st.session_state["last_notice"] = notice
    st.session_state["last_recommendation"] = result

    primary = st.columns(4)
    primary[0].metric("Recommended bid", fmt_currency(result["bid_recommended"]))
    primary[1].metric("Estimated bid rate", fmt_ratio_percent(result["bid_rate_est"]))
    primary[2].metric("Estimated planned price", fmt_currency(result["est_price_hat"]))
    primary[3].metric("Estimated lower limit", fmt_currency(result["lower_limit_hat"]))

    risk = st.columns(4)
    risk[0].metric("Valid probability", fmt_percent(result["mc_p_valid"]))
    risk[1].metric("Below lower limit", fmt_percent(result["mc_p_inv_below"]))
    risk[2].metric("Above est. price", fmt_percent(result["mc_p_inv_above"]))
    risk[3].metric("Safety margin", f"{result['safety_margin']:.6f}")

    st.markdown("### Distribution view")
    dist = pd.DataFrame(
        [
            {"metric": "q20", "value": result["q20"]},
            {"metric": "q50", "value": result["q50"]},
            {"metric": "q80", "value": result["q80"]},
            {"metric": "adjusted p-ratio", "value": result["p_hat_adj"]},
            {"metric": "best delta", "value": result["mc_best_delta"]},
        ]
    )
    st.dataframe(dist, width="stretch", hide_index=True)

    with st.expander("Raw recommendation payload"):
        st.json(result)

    st.markdown("### Save to bid log")
    if st.button("Save current recommendation to my_bids", width="stretch"):
        try:
            init_db()
            init_my_bids()
            with db_session() as conn:
                upsert_my_bid(
                    conn,
                    {
                        "notice_no": notice["notice_no"],
                        "notice_name": notice["notice_name"],
                        "org_name": notice["org_name"],
                        "region": notice["region"],
                        "work_type": notice["work_type"],
                        "base_amount": notice["base_amount"],
                        "lower_rate": lower_rate_percent,
                        "open_datetime": notice["open_datetime"],
                        "recommended_amt": result["bid_recommended"],
                        "mc_valid_pct": result["mc_p_valid"] * 100.0,
                        "status": "pending",
                        "memo": "Saved from Streamlit recommendation view.",
                    },
                )
            st.success("Recommendation saved to my_bids.")
        except Exception as exc:
            st.error(str(exc))


def render_bid_log() -> None:
    st.subheader("Bid Log")
    st.caption("Track pending and recorded bids stored in `my_bids`.")

    bids = load_bid_log()
    if bids.empty:
        st.info("No saved bids yet.")
        return

    summary = st.columns(4)
    summary[0].metric("Saved bids", f"{len(bids):,}")
    summary[1].metric("Pending", f"{(bids['status'] == 'pending').sum():,}" if "status" in bids else "0")
    summary[2].metric("Won", f"{(bids['status'] == 'won').sum():,}" if "status" in bids else "0")
    summary[3].metric("Invalid", f"{(bids['status'] == 'invalid').sum():,}" if "status" in bids else "0")

    st.dataframe(bids, width="stretch", hide_index=True)


def render_reports() -> None:
    st.subheader("Operational Reports")
    st.caption("Review data readiness and retrospective validation before collecting, training, or bidding.")

    quality_col, validation_col = st.columns(2)

    with quality_col:
        st.markdown("### Data Quality")
        min_training_rows = int(
            st.number_input(
                "Minimum training-ready rows",
                min_value=1,
                value=30,
                step=1,
                key="quality_min_training_rows",
            )
        )

        try:
            quality_report = load_quality_report(min_training_rows=min_training_rows)
        except Exception as exc:
            st.error(f"Failed to load quality report: {exc}")
            quality_report = None

        if quality_report is None:
            st.info("A database file is required before a quality report can be generated.")
        else:
            totals = quality_report.get("totals", {})
            training = quality_report.get("training", {})
            warnings = quality_report.get("warnings", [])
            recent_runs = quality_report.get("recent_runs", {})
            latest_build = recent_runs.get("build") or {}
            latest_train = recent_runs.get("train") or {}
            quality_history = load_report_history(report_type="quality", limit=5)

            top_metrics = st.columns(4)
            top_metrics[0].metric("Tenders", f"{totals.get('tenders', 0):,}")
            top_metrics[1].metric("Training-ready", f"{training.get('ready_rows', 0):,}")
            top_metrics[2].metric("Warnings", f"{len(warnings):,}")
            top_metrics[3].metric("Reserve rows", f"{totals.get('reserve_prices', 0):,}")

            run_metrics = st.columns(2)
            run_metrics[0].metric("Latest build", latest_build.get("status", "none"))
            run_metrics[1].metric("Latest train", latest_train.get("status", "none"))

            coverage_rows = []
            for key, entry in quality_report.get("coverage", {}).items():
                coverage_rows.append(
                    {
                        "field": key,
                        "count": entry.get("count", 0),
                        "pct": round(entry.get("pct", 0.0), 2),
                    }
                )
            if coverage_rows:
                st.markdown("#### Coverage")
                st.dataframe(pd.DataFrame(coverage_rows), width="stretch", hide_index=True)

            anomaly_rows = [
                {"anomaly": key, "count": value}
                for key, value in quality_report.get("anomalies", {}).items()
            ]
            if anomaly_rows:
                st.markdown("#### Anomalies")
                st.dataframe(pd.DataFrame(anomaly_rows), width="stretch", hide_index=True)

            with st.expander("Quality warnings", expanded=bool(warnings)):
                if warnings:
                    for warning in warnings:
                        st.write(f"- {warning}")
                else:
                    st.write("No immediate quality warnings.")

            comparison_report = quality_report
            comparison_mode = quality_report.get("comparison_mode", "latest")
            if not quality_history.empty:
                quality_snapshot_options = {
                    "Latest saved snapshot": None,
                    **{
                        f"#{int(row['id'])} {row['generated_at']} {row.get('label') or ''}".strip(): int(row["id"])
                        for _, row in quality_history.iterrows()
                    },
                }
                selected_quality_option = st.selectbox(
                    "Compare against quality snapshot",
                    options=list(quality_snapshot_options.keys()),
                    key="quality_compare_snapshot",
                )
                selected_quality_snapshot_id = quality_snapshot_options[selected_quality_option]
                if selected_quality_snapshot_id is not None:
                    comparison_report = load_quality_report(
                        min_training_rows=min_training_rows,
                        compare_snapshot_id=selected_quality_snapshot_id,
                    ) or comparison_report
                    comparison_mode = comparison_report.get("comparison_mode", "selected")

            comparison = comparison_report.get("comparison")
            comparison_rows = load_report_comparison_rows(comparison_report)
            if comparison and not comparison_rows.empty:
                heading = (
                    "#### Compared To Selected Snapshot"
                    if comparison_mode == "selected"
                    else "#### Compared To Latest Snapshot"
                )
                st.markdown(heading)
                st.caption(
                    f"Snapshot #{comparison.get('previous_snapshot_id')} "
                    f"at {comparison.get('previous_generated_at')}"
                )
                if comparison.get("previous_label"):
                    st.caption(f"Label: {comparison.get('previous_label')}")
                compare_metrics = st.columns(2)
                compare_metrics[0].metric(
                    "Warning delta",
                    comparison.get("warning_delta_display", "-"),
                )
                compare_metrics[1].metric(
                    "Previous warnings",
                    f"{comparison.get('warning_count_previous', 0):,}",
                )
                st.dataframe(comparison_rows, width="stretch", hide_index=True)
            else:
                st.caption("Save a quality snapshot to unlock direct comparison.")

            if st.button("Save quality snapshot", key="save_quality_snapshot", width="stretch"):
                snapshot_id = save_report_snapshot_from_ui(
                    "quality",
                    quality_report,
                    params={"min_training_rows": min_training_rows},
                    label=f"quality min_rows={min_training_rows}",
                )
                st.success(f"Saved quality snapshot #{snapshot_id}.")

            if not quality_history.empty:
                st.markdown("#### Saved Snapshots")
                st.dataframe(quality_history, width="stretch", hide_index=True)
                if len(quality_history) >= 2:
                    st.markdown("#### Compare Saved Snapshots")
                    quality_pair_options = {
                        f"#{int(row['id'])} {row['generated_at']} {row.get('label') or ''}".strip(): int(row["id"])
                        for _, row in quality_history.iterrows()
                    }
                    pair_cols = st.columns(2)
                    selected_quality_current = pair_cols[0].selectbox(
                        "Current quality snapshot",
                        options=list(quality_pair_options.keys()),
                        key="quality_pair_current_snapshot",
                    )
                    selected_quality_previous = pair_cols[1].selectbox(
                        "Previous quality snapshot",
                        options=list(quality_pair_options.keys()),
                        index=min(1, len(quality_pair_options) - 1),
                        key="quality_pair_previous_snapshot",
                    )
                    current_quality_snapshot_id = quality_pair_options[selected_quality_current]
                    previous_quality_snapshot_id = quality_pair_options[selected_quality_previous]
                    if current_quality_snapshot_id == previous_quality_snapshot_id:
                        st.caption("Choose two different quality snapshots to compare saved history directly.")
                    else:
                        pair_payload = load_snapshot_pair_comparison(
                            "quality",
                            current_snapshot_id=current_quality_snapshot_id,
                            previous_snapshot_id=previous_quality_snapshot_id,
                        )
                        if pair_payload:
                            pair_comparison = pair_payload["comparison"]
                            pair_rows = load_comparison_rows(pair_comparison)
                            st.caption(
                                f"Current #{pair_comparison.get('current_snapshot_id')} vs "
                                f"previous #{pair_comparison.get('previous_snapshot_id')}"
                            )
                            st.dataframe(pair_rows, width="stretch", hide_index=True)
            else:
                st.caption("No quality snapshots saved yet.")

    with validation_col:
        st.markdown("### Validation Snapshot")
        with st.form("validation_report_form", clear_on_submit=False):
            max_rows = int(
                st.number_input(
                    "Validation rows",
                    min_value=5,
                    max_value=500,
                    value=50,
                    step=5,
                    key="validation_max_rows",
                )
            )
            mc_samples = int(
                st.number_input(
                    "Monte Carlo samples",
                    min_value=50,
                    max_value=5000,
                    value=250,
                    step=50,
                    key="validation_mc_samples",
                )
            )
            submitted = st.form_submit_button("Generate validation snapshot", width="stretch")

        if submitted:
            try:
                with st.spinner("Building validation snapshot..."):
                    st.session_state["validation_report"] = load_validation_report(
                        max_rows=max_rows,
                        n_mc_samples=mc_samples,
                    )
                    st.session_state["validation_report_params"] = {
                        "max_rows": max_rows,
                        "n_mc_samples": mc_samples,
                    }
            except Exception as exc:
                st.error(f"Failed to build validation report: {exc}")
                st.session_state["validation_report"] = None

        validation_report = st.session_state.get("validation_report")
        params = st.session_state.get("validation_report_params", {})
        validation_history = load_report_history(report_type="validation", limit=5)

        if validation_report is None:
            if not Path(DB_PATH).exists():
                st.info("A database file is required before validation can run.")
            elif not Path(MODEL_PATH).exists():
                st.info("A trained model bundle is required before validation can run.")
            else:
                st.info("Generate a validation snapshot to review calibration and backtest metrics.")
        else:
            scope = validation_report.get("scope", {})
            calibration = validation_report.get("calibration", {})
            backtest = validation_report.get("backtest", {})
            warnings = validation_report.get("warnings", [])

            st.caption(
                "Using "
                f"{scope.get('evaluated_rows', 0):,} rows"
                f" with {params.get('n_mc_samples', 0):,} Monte Carlo samples."
            )

            summary = st.columns(4)
            summary[0].metric("Q50 coverage", fmt_percent(calibration.get("q50_coverage")))
            summary[1].metric("20-80 cover", fmt_percent(calibration.get("interval_20_80_coverage")))
            summary[2].metric("Valid rate", fmt_percent(backtest.get("valid_rate")))
            summary[3].metric("Avg MC valid", fmt_percent(backtest.get("avg_mc_valid_probability")))

            errors = validation_report.get("errors", {})
            error_cols = st.columns(3)
            error_cols[0].metric("P_ratio MAE", f"{errors.get('p_ratio_mae', 0.0):.6f}")
            error_cols[1].metric("Est-price MAE", fmt_currency(errors.get("est_price_mae")))
            error_cols[2].metric(
                "Abs err pct MAE",
                f"{backtest.get('est_price_abs_error_pct_mae', 0.0):.2f}%",
            )

            period_rows = validation_report.get("periods", [])
            if period_rows:
                st.markdown("#### Period Summary")
                st.dataframe(pd.DataFrame(period_rows), width="stretch", hide_index=True)

            drift_summary = validation_report.get("drift_summary", {})
            drift_rows = load_drift_summary_rows(validation_report)
            st.markdown("#### Monthly Drift")
            drift_metrics = st.columns(3)
            drift_metrics[0].metric("Status", str(drift_summary.get("status", "-")).replace("_", " "))
            drift_metrics[1].metric("Latest period", drift_summary.get("latest_period") or "-")
            drift_metrics[2].metric(
                "Baseline periods",
                f"{len(drift_summary.get('baseline_periods') or []):,}",
            )
            if not drift_rows.empty:
                baseline_periods = drift_summary.get("baseline_periods") or []
                if baseline_periods:
                    st.caption("Baseline: " + ", ".join(baseline_periods))
                st.dataframe(drift_rows, width="stretch", hide_index=True)
            else:
                st.caption(drift_summary.get("reason", "Need more monthly history to evaluate drift."))

            with st.expander("Validation warnings", expanded=bool(warnings)):
                if warnings:
                    for warning in warnings:
                        st.write(f"- {warning}")
                else:
                    st.write("No immediate validation warnings.")

            comparison_report = validation_report
            comparison_mode = validation_report.get("comparison_mode", "latest")
            if not validation_history.empty:
                validation_snapshot_options = {
                    "Latest saved snapshot": None,
                    **{
                        f"#{int(row['id'])} {row['generated_at']} {row.get('label') or ''}".strip(): int(row["id"])
                        for _, row in validation_history.iterrows()
                    },
                }
                selected_validation_option = st.selectbox(
                    "Compare against validation snapshot",
                    options=list(validation_snapshot_options.keys()),
                    key="validation_compare_snapshot",
                )
                selected_validation_snapshot_id = validation_snapshot_options[selected_validation_option]
                if selected_validation_snapshot_id is not None:
                    comparison_report = load_validation_report(
                        max_rows=int(params.get("max_rows", 50) or 50),
                        n_mc_samples=int(params.get("n_mc_samples", 250) or 250),
                        compare_snapshot_id=selected_validation_snapshot_id,
                    ) or comparison_report
                    comparison_mode = comparison_report.get("comparison_mode", "selected")

            comparison = comparison_report.get("comparison")
            comparison_rows = load_report_comparison_rows(comparison_report)
            if comparison and not comparison_rows.empty:
                heading = (
                    "#### Compared To Selected Snapshot"
                    if comparison_mode == "selected"
                    else "#### Compared To Latest Snapshot"
                )
                st.markdown(heading)
                st.caption(
                    f"Snapshot #{comparison.get('previous_snapshot_id')} "
                    f"at {comparison.get('previous_generated_at')}"
                )
                if comparison.get("previous_label"):
                    st.caption(f"Label: {comparison.get('previous_label')}")
                compare_metrics = st.columns(2)
                compare_metrics[0].metric(
                    "Warning delta",
                    comparison.get("warning_delta_display", "-"),
                )
                compare_metrics[1].metric(
                    "Previous warnings",
                    f"{comparison.get('warning_count_previous', 0):,}",
                )
                st.dataframe(comparison_rows, width="stretch", hide_index=True)
            else:
                st.caption("Save a validation snapshot to unlock direct comparison.")

            if st.button("Save validation snapshot", key="save_validation_snapshot", width="stretch"):
                snapshot_id = save_report_snapshot_from_ui(
                    "validation",
                    validation_report,
                    params=params,
                    model_path=MODEL_PATH,
                    label=(
                        f"validation rows={params.get('max_rows', 0)} "
                        f"mc={params.get('n_mc_samples', 0)}"
                    ),
                )
                st.success(f"Saved validation snapshot #{snapshot_id}.")

            with st.expander("Raw validation payload"):
                st.json(validation_report)

        if not validation_history.empty:
            st.markdown("#### Saved Snapshots")
            st.dataframe(validation_history, width="stretch", hide_index=True)
            validation_trend = load_validation_snapshot_trend(limit=10)
            validation_trend_rows = load_validation_snapshot_trend_rows(validation_trend)
            if validation_trend:
                st.markdown("#### Saved Snapshot Trend")
                trend_metrics = st.columns(3)
                trend_metrics[0].metric(
                    "Trend status",
                    str(validation_trend.get("status", "-")).replace("_", " "),
                )
                trend_metrics[1].metric(
                    "Snapshots",
                    f"{validation_trend.get('snapshots_considered', 0):,}",
                )
                trend_metrics[2].metric(
                    "Latest snapshot",
                    f"#{validation_trend.get('latest_snapshot_id') or '-'}",
                )
                if not validation_trend_rows.empty:
                    baseline_ids = validation_trend.get("baseline_snapshot_ids") or []
                    if baseline_ids:
                        st.caption("Baseline snapshots: " + ", ".join(f"#{snapshot_id}" for snapshot_id in baseline_ids))
                    st.dataframe(validation_trend_rows, width="stretch", hide_index=True)
                else:
                    st.caption(
                        validation_trend.get(
                            "reason",
                            "Need more saved validation snapshots to evaluate trend.",
                        )
                    )
            if len(validation_history) >= 2:
                st.markdown("#### Compare Saved Snapshots")
                validation_pair_options = {
                    f"#{int(row['id'])} {row['generated_at']} {row.get('label') or ''}".strip(): int(row["id"])
                    for _, row in validation_history.iterrows()
                }
                pair_cols = st.columns(2)
                selected_validation_current = pair_cols[0].selectbox(
                    "Current validation snapshot",
                    options=list(validation_pair_options.keys()),
                    key="validation_pair_current_snapshot",
                )
                selected_validation_previous = pair_cols[1].selectbox(
                    "Previous validation snapshot",
                    options=list(validation_pair_options.keys()),
                    index=min(1, len(validation_pair_options) - 1),
                    key="validation_pair_previous_snapshot",
                )
                current_validation_snapshot_id = validation_pair_options[selected_validation_current]
                previous_validation_snapshot_id = validation_pair_options[selected_validation_previous]
                if current_validation_snapshot_id == previous_validation_snapshot_id:
                    st.caption("Choose two different validation snapshots to compare saved history directly.")
                else:
                    pair_payload = load_snapshot_pair_comparison(
                        "validation",
                        current_snapshot_id=current_validation_snapshot_id,
                        previous_snapshot_id=previous_validation_snapshot_id,
                    )
                    if pair_payload:
                        pair_comparison = pair_payload["comparison"]
                        pair_rows = load_comparison_rows(pair_comparison)
                        st.caption(
                            f"Current #{pair_comparison.get('current_snapshot_id')} vs "
                            f"previous #{pair_comparison.get('previous_snapshot_id')}"
                        )
                        st.dataframe(pair_rows, width="stretch", hide_index=True)
        else:
            st.caption("No validation snapshots saved yet.")

    st.markdown("### Pipeline Run History")
    build_history = load_build_run_history(limit=10)
    train_history = load_train_run_history(limit=10)

    if build_history.empty and train_history.empty:
        st.info("Run collection or training first to populate build/train history.")
        return

    build_tab, train_tab = st.tabs(["Build Runs", "Train Runs"])

    with build_tab:
        if build_history.empty:
            st.caption("No build runs recorded yet.")
        else:
            metrics = st.columns(4)
            metrics[0].metric("Build runs", f"{len(build_history):,}")
            metrics[1].metric("Completed", f"{(build_history['status'] == 'completed').sum():,}")
            metrics[2].metric("Failed", f"{(build_history['status'] == 'failed').sum():,}")
            metrics[3].metric("Latest", str(build_history.iloc[0]["status"]))
            st.dataframe(build_history, width="stretch", hide_index=True)

    with train_tab:
        if train_history.empty:
            st.caption("No train runs recorded yet.")
        else:
            metrics = st.columns(4)
            metrics[0].metric("Train runs", f"{len(train_history):,}")
            metrics[1].metric("Completed", f"{(train_history['status'] == 'completed').sum():,}")
            metrics[2].metric("Failed", f"{(train_history['status'] == 'failed').sum():,}")
            metrics[3].metric("Latest", str(train_history.iloc[0]["status"]))
            st.dataframe(train_history, width="stretch", hide_index=True)


def render_docs() -> None:
    st.subheader("Repository Docs")
    rows = []
    for path in DOC_FILES:
        rows.append(
            {
                "document": path.name,
                "path": str(path),
                "exists": path.exists(),
            }
        )
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)


def main() -> None:
    st.set_page_config(
        page_title="AuctionMaster",
        page_icon="AM",
        layout="wide",
    )

    render_header()
    render_sidebar()

    overview_tab, recommend_tab, bids_tab, reports_tab, docs_tab = st.tabs(
        ["Overview", "Recommend", "Bid Log", "Reports", "Docs"]
    )

    with overview_tab:
        render_overview()

    with recommend_tab:
        render_recommendation()

    with bids_tab:
        render_bid_log()

    with reports_tab:
        render_reports()

    with docs_tab:
        render_docs()
