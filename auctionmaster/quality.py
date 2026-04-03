"""Database quality reporting helpers for AuctionMaster."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from auctionmaster.db import get_latest_build_run, get_latest_train_run
from auctionmaster.features import P_RATIO_MAX, P_RATIO_MIN

logger = logging.getLogger(__name__)


def _percent(numerator: int, denominator: int) -> float:
    """Return a percentage in the range 0..100."""
    if denominator <= 0:
        return 0.0
    return float((numerator / denominator) * 100.0)


def _count(conn, where_sql: str) -> int:
    """Count tender rows matching a WHERE clause fragment."""
    sql = f"SELECT COUNT(*) FROM tenders WHERE {where_sql}"
    return int(conn.execute(sql).fetchone()[0])


def build_quality_report(conn, min_training_rows: int = 30) -> dict[str, Any]:
    """Build a repository-native quality report from the SQLite database."""
    totals = {
        "tenders": int(conn.execute("SELECT COUNT(*) FROM tenders").fetchone()[0]),
        "reserve_prices": int(conn.execute("SELECT COUNT(*) FROM reserve_prices").fetchone()[0]),
        "my_bids": int(conn.execute("SELECT COUNT(*) FROM my_bids").fetchone()[0]),
        "build_runs": int(conn.execute("SELECT COUNT(*) FROM build_runs").fetchone()[0]),
        "train_runs": int(conn.execute("SELECT COUNT(*) FROM train_runs").fetchone()[0]),
    }
    total_tenders = totals["tenders"]

    coverage_counts = {
        "notice_name": _count(conn, "notice_name IS NOT NULL AND trim(notice_name) != ''"),
        "org_name": _count(conn, "org_name IS NOT NULL AND trim(org_name) != ''"),
        "region": _count(conn, "region IS NOT NULL AND trim(region) != ''"),
        "work_type": _count(conn, "work_type IS NOT NULL AND trim(work_type) != ''"),
        "base_amount": _count(conn, "base_amount IS NOT NULL AND base_amount > 0"),
        "open_datetime": _count(conn, "open_datetime IS NOT NULL AND trim(open_datetime) != ''"),
        "est_price": _count(conn, "est_price IS NOT NULL AND est_price > 0"),
        "win_bid": _count(conn, "win_bid IS NOT NULL AND win_bid > 0"),
        "bidders_count": _count(conn, "bidders_count IS NOT NULL AND bidders_count > 0"),
        "lower_rate": _count(conn, "lower_rate IS NOT NULL AND lower_rate > 0"),
        "openg_corp_info": _count(conn, "openg_corp_info IS NOT NULL AND trim(openg_corp_info) != ''"),
    }

    coverage = {
        key: {
            "count": value,
            "pct": _percent(value, total_tenders),
        }
        for key, value in coverage_counts.items()
    }

    training_ready = _count(
        conn,
        "base_amount IS NOT NULL AND base_amount > 0 AND est_price IS NOT NULL AND est_price > 0",
    )
    reserve_covered = int(
        conn.execute(
            """
            SELECT COUNT(DISTINCT notice_no || '::' || notice_ord)
            FROM reserve_prices
            """
        ).fetchone()[0]
    )
    notices_with_multiple_orders = int(
        conn.execute(
            """
            SELECT COUNT(*)
            FROM (
                SELECT notice_no
                FROM tenders
                GROUP BY notice_no
                HAVING COUNT(DISTINCT notice_ord) > 1
            )
            """
        ).fetchone()[0]
    )

    anomalies = {
        "p_ratio_out_of_range": _count(
            conn,
            "base_amount IS NOT NULL AND base_amount > 0 "
            "AND est_price IS NOT NULL AND est_price > 0 "
            f"AND ((est_price / base_amount) < {P_RATIO_MIN} OR (est_price / base_amount) > {P_RATIO_MAX})",
        ),
        "lower_rate_out_of_range": _count(
            conn,
            "lower_rate IS NOT NULL AND (lower_rate <= 0 OR lower_rate > 100)",
        ),
        "negative_or_zero_base_amount": _count(
            conn,
            "base_amount IS NOT NULL AND base_amount <= 0",
        ),
        "negative_or_zero_est_price": _count(
            conn,
            "est_price IS NOT NULL AND est_price <= 0",
        ),
        "negative_or_zero_win_bid": _count(
            conn,
            "win_bid IS NOT NULL AND win_bid <= 0",
        ),
        "future_open_datetime": _count(
            conn,
            "open_datetime IS NOT NULL AND open_datetime > datetime('now', '+9 hours')",
        ),
    }

    open_range_row = conn.execute(
        "SELECT MIN(open_datetime), MAX(open_datetime) FROM tenders WHERE open_datetime IS NOT NULL"
    ).fetchone()
    latest_update_row = conn.execute(
        "SELECT MAX(updated_at) FROM tenders WHERE updated_at IS NOT NULL"
    ).fetchone()

    top_regions = [
        dict(row)
        for row in conn.execute(
            """
            SELECT COALESCE(NULLIF(trim(region), ''), '__MISSING__') AS label, COUNT(*) AS count
            FROM tenders
            GROUP BY COALESCE(NULLIF(trim(region), ''), '__MISSING__')
            ORDER BY count DESC, label ASC
            LIMIT 5
            """
        ).fetchall()
    ]
    top_work_types = [
        dict(row)
        for row in conn.execute(
            """
            SELECT COALESCE(NULLIF(trim(work_type), ''), '__MISSING__') AS label, COUNT(*) AS count
            FROM tenders
            GROUP BY COALESCE(NULLIF(trim(work_type), ''), '__MISSING__')
            ORDER BY count DESC, label ASC
            LIMIT 5
            """
        ).fetchall()
    ]

    warnings: list[str] = []
    latest_build_run = get_latest_build_run(conn)
    latest_train_run = get_latest_train_run(conn)
    if total_tenders == 0:
        warnings.append("No tenders are loaded yet.")
    if training_ready < min_training_rows:
        warnings.append(
            f"Training-ready rows are below the recommended minimum ({training_ready} < {min_training_rows})."
        )
    if coverage["est_price"]["pct"] < 60.0:
        warnings.append("Estimated-price coverage is below 60%.")
    if coverage["base_amount"]["pct"] < 60.0:
        warnings.append("Base-amount coverage is below 60%.")
    if coverage["lower_rate"]["pct"] < 60.0:
        warnings.append("Lower-rate coverage is below 60%.")
    if anomalies["p_ratio_out_of_range"] > 0:
        warnings.append(
            f"{anomalies['p_ratio_out_of_range']} rows have P_ratio outside [{P_RATIO_MIN:.2f}, {P_RATIO_MAX:.2f}]."
        )
    if anomalies["lower_rate_out_of_range"] > 0:
        warnings.append(f"{anomalies['lower_rate_out_of_range']} rows have lower_rate outside (0, 100].")
    if latest_build_run is None:
        warnings.append("No build metadata has been recorded yet.")
    elif latest_build_run.get("status") != "completed":
        warnings.append(f"Latest build run did not complete cleanly (status={latest_build_run.get('status')}).")
    if latest_train_run is None:
        warnings.append("No train metadata has been recorded yet.")
    elif latest_train_run.get("status") != "completed":
        warnings.append(f"Latest train run did not complete cleanly (status={latest_train_run.get('status')}).")

    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "minimum_training_rows": min_training_rows,
        "totals": totals,
        "coverage": coverage,
        "training": {
            "ready_rows": training_ready,
            "ready_pct": _percent(training_ready, total_tenders),
        },
        "reserve_prices": {
            "rows": totals["reserve_prices"],
            "covered_tenders": reserve_covered,
            "covered_pct": _percent(reserve_covered, total_tenders),
        },
        "shape": {
            "notices_with_multiple_orders": notices_with_multiple_orders,
            "top_regions": top_regions,
            "top_work_types": top_work_types,
        },
        "anomalies": anomalies,
        "freshness": {
            "open_datetime_min": open_range_row[0],
            "open_datetime_max": open_range_row[1],
            "latest_tender_update": latest_update_row[0],
        },
        "recent_runs": {
            "build": latest_build_run,
            "train": latest_train_run,
        },
        "warnings": warnings,
    }

    logger.info(
        "Built quality report: tenders=%d training_ready=%d warnings=%d",
        total_tenders,
        training_ready,
        len(warnings),
    )
    return report
