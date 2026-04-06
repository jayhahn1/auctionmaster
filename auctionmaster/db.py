"""SQLite schema and data-access helpers for AuctionMaster."""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from typing import Any, Generator, Optional

from auctionmaster.config import DB_PATH

logger = logging.getLogger(__name__)


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tenders (
    notice_no        TEXT    NOT NULL,
    notice_ord       TEXT    NOT NULL,
    notice_name      TEXT,
    org_name         TEXT,
    region           TEXT,
    work_type        TEXT,
    base_amount      REAL,
    open_datetime    TEXT,
    est_price        REAL,
    win_bid          REAL,
    second_bid       REAL,
    bidders_count    INTEGER,
    lower_rate       REAL,
    openg_corp_info  TEXT,
    raw_progress     TEXT,
    created_at       TEXT    DEFAULT CURRENT_TIMESTAMP,
    updated_at       TEXT    DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (notice_no, notice_ord)
);

CREATE TABLE IF NOT EXISTS reserve_prices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    notice_no       TEXT    NOT NULL,
    notice_ord      TEXT    NOT NULL,
    bid_clsfc_no    TEXT,
    rbid_no         TEXT,
    seq_no          INTEGER,
    reserve_price   REAL,
    is_drawn        INTEGER DEFAULT 0,
    draw_count      INTEGER DEFAULT 0,
    created_at      TEXT    DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (notice_no, notice_ord) REFERENCES tenders(notice_no, notice_ord)
);

CREATE UNIQUE INDEX IF NOT EXISTS uix_reserve
    ON reserve_prices(notice_no, notice_ord, seq_no);

CREATE INDEX IF NOT EXISTS idx_tenders_open
    ON tenders(open_datetime);

CREATE INDEX IF NOT EXISTS idx_tenders_org
    ON tenders(org_name);

CREATE INDEX IF NOT EXISTS idx_reserve_notice
    ON reserve_prices(notice_no, notice_ord);
"""


MY_BIDS_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS my_bids (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    notice_no        TEXT    NOT NULL UNIQUE,
    notice_name      TEXT,
    org_name         TEXT,
    region           TEXT,
    work_type        TEXT,
    base_amount      REAL,
    lower_rate       REAL,
    bid_deadline     TEXT,
    open_datetime    TEXT,
    my_bid_amount    REAL,
    my_bid_rate      REAL,
    recommended_amt  REAL,
    mc_valid_pct     REAL,
    status           TEXT    DEFAULT 'pending',
    actual_win_amt   REAL,
    actual_lower_amt REAL,
    is_my_win        INTEGER DEFAULT 0,
    memo             TEXT,
    registered_at    TEXT    DEFAULT CURRENT_TIMESTAMP,
    updated_at       TEXT    DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_mybids_status
    ON my_bids(status);

CREATE INDEX IF NOT EXISTS idx_mybids_open
    ON my_bids(open_datetime);
"""


RUN_METADATA_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS build_runs (
    id                          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at                  TEXT    NOT NULL,
    completed_at                TEXT,
    status                      TEXT    NOT NULL,
    db_path                     TEXT,
    start_date                  TEXT,
    end_date                    TEXT,
    chunk_days                  INTEGER,
    enrich_notices              INTEGER DEFAULT 0,
    filter_regions_json         TEXT,
    total_days                  INTEGER,
    opening_rows                INTEGER DEFAULT 0,
    reserve_price_rows          INTEGER DEFAULT 0,
    award_rows                  INTEGER DEFAULT 0,
    notice_rows                 INTEGER DEFAULT 0,
    filtered_out_rows           INTEGER DEFAULT 0,
    total_tenders_after         INTEGER,
    tenders_with_est_price_after INTEGER,
    tenders_with_win_bid_after  INTEGER,
    total_reserve_prices_after  INTEGER,
    open_dt_min_after           TEXT,
    open_dt_max_after           TEXT,
    error_message               TEXT,
    created_at                  TEXT    DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_build_runs_started
    ON build_runs(started_at DESC);

CREATE INDEX IF NOT EXISTS idx_build_runs_status
    ON build_runs(status);

CREATE TABLE IF NOT EXISTS train_runs (
    id                          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at                  TEXT    NOT NULL,
    completed_at                TEXT,
    status                      TEXT    NOT NULL,
    db_path                     TEXT,
    model_path                  TEXT,
    test_ratio                  REAL,
    filter_regions_json         TEXT,
    filter_work_types_json      TEXT,
    date_start                  TEXT,
    date_end                    TEXT,
    raw_training_rows           INTEGER DEFAULT 0,
    prepared_rows               INTEGER DEFAULT 0,
    n_train                     INTEGER DEFAULT 0,
    n_test                      INTEGER DEFAULT 0,
    test_mae                    REAL,
    test_rmse                   REAL,
    sim_valid_rate              REAL,
    sim_inv_below               REAL,
    sim_inv_above               REAL,
    safety_margin               REAL,
    quantiles_json              TEXT,
    error_message               TEXT,
    created_at                  TEXT    DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_train_runs_started
    ON train_runs(started_at DESC);

CREATE INDEX IF NOT EXISTS idx_train_runs_status
    ON train_runs(status);
"""


REPORT_SNAPSHOT_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS report_snapshots (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    report_type         TEXT    NOT NULL,
    generated_at        TEXT,
    db_path             TEXT,
    model_path          TEXT,
    label               TEXT,
    params_json         TEXT,
    summary_json        TEXT,
    report_json         TEXT    NOT NULL,
    source_build_run_id INTEGER,
    source_train_run_id INTEGER,
    created_at          TEXT    DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_report_snapshots_type_created
    ON report_snapshots(report_type, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_report_snapshots_generated
    ON report_snapshots(generated_at DESC);
"""


def _json_dumps(value: Any) -> str:
    """Serialize a JSON-friendly value for SQLite storage."""
    return json.dumps(value, ensure_ascii=False)


def _json_loads(value: Optional[str]) -> Any:
    """Deserialize a JSON string when present."""
    if not value:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


def get_connection(db_path: str = DB_PATH) -> sqlite3.Connection:
    """Create a SQLite connection with the repository defaults enabled."""
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


@contextmanager
def db_session(db_path: str = DB_PATH) -> Generator[sqlite3.Connection, None, None]:
    """Open a connection, commit on success, and roll back on failure."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str = DB_PATH) -> None:
    """Initialize both the tender tables and the operator bid log table."""
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.executescript(MY_BIDS_SCHEMA_SQL)
        conn.executescript(RUN_METADATA_SCHEMA_SQL)
        conn.executescript(REPORT_SNAPSHOT_SCHEMA_SQL)
    logger.info("DB initialized: %s", db_path)


def init_my_bids(db_path: str = DB_PATH) -> None:
    """Initialize only the `my_bids` table."""
    with db_session(db_path) as conn:
        conn.executescript(MY_BIDS_SCHEMA_SQL)
    logger.info("my_bids initialized: %s", db_path)


def create_build_run(conn: sqlite3.Connection, record: dict) -> int:
    """Insert a build-run metadata row and return its primary key."""
    sql = """
    INSERT INTO build_runs (
        started_at, completed_at, status, db_path, start_date, end_date,
        chunk_days, enrich_notices, filter_regions_json, total_days,
        opening_rows, reserve_price_rows, award_rows, notice_rows,
        filtered_out_rows, total_tenders_after, tenders_with_est_price_after,
        tenders_with_win_bid_after, total_reserve_prices_after,
        open_dt_min_after, open_dt_max_after, error_message
    ) VALUES (
        :started_at, :completed_at, :status, :db_path, :start_date, :end_date,
        :chunk_days, :enrich_notices, :filter_regions_json, :total_days,
        :opening_rows, :reserve_price_rows, :award_rows, :notice_rows,
        :filtered_out_rows, :total_tenders_after, :tenders_with_est_price_after,
        :tenders_with_win_bid_after, :total_reserve_prices_after,
        :open_dt_min_after, :open_dt_max_after, :error_message
    )
    """
    defaults = {
        "started_at": None,
        "completed_at": None,
        "status": "running",
        "db_path": None,
        "start_date": None,
        "end_date": None,
        "chunk_days": None,
        "enrich_notices": 0,
        "filter_regions_json": _json_dumps([]),
        "total_days": None,
        "opening_rows": 0,
        "reserve_price_rows": 0,
        "award_rows": 0,
        "notice_rows": 0,
        "filtered_out_rows": 0,
        "total_tenders_after": None,
        "tenders_with_est_price_after": None,
        "tenders_with_win_bid_after": None,
        "total_reserve_prices_after": None,
        "open_dt_min_after": None,
        "open_dt_max_after": None,
        "error_message": None,
    }
    payload = defaults | record
    if "filter_regions_json" not in record and "filter_regions" in record:
        payload["filter_regions_json"] = _json_dumps(record.get("filter_regions") or [])
    cursor = conn.execute(sql, payload)
    return int(cursor.lastrowid)


def update_build_run(conn: sqlite3.Connection, run_id: int, record: dict) -> None:
    """Update a build-run metadata row."""
    allowed_fields = {
        "completed_at",
        "status",
        "opening_rows",
        "reserve_price_rows",
        "award_rows",
        "notice_rows",
        "filtered_out_rows",
        "total_tenders_after",
        "tenders_with_est_price_after",
        "tenders_with_win_bid_after",
        "total_reserve_prices_after",
        "open_dt_min_after",
        "open_dt_max_after",
        "error_message",
    }
    updates = {key: value for key, value in record.items() if key in allowed_fields}
    if not updates:
        return
    assignments = ", ".join(f"{key} = :{key}" for key in updates)
    params = updates | {"run_id": run_id}
    conn.execute(f"UPDATE build_runs SET {assignments} WHERE id = :run_id", params)


def create_train_run(conn: sqlite3.Connection, record: dict) -> int:
    """Insert a train-run metadata row and return its primary key."""
    sql = """
    INSERT INTO train_runs (
        started_at, completed_at, status, db_path, model_path, test_ratio,
        filter_regions_json, filter_work_types_json, date_start, date_end,
        raw_training_rows, prepared_rows, n_train, n_test,
        test_mae, test_rmse, sim_valid_rate, sim_inv_below, sim_inv_above,
        safety_margin, quantiles_json, error_message
    ) VALUES (
        :started_at, :completed_at, :status, :db_path, :model_path, :test_ratio,
        :filter_regions_json, :filter_work_types_json, :date_start, :date_end,
        :raw_training_rows, :prepared_rows, :n_train, :n_test,
        :test_mae, :test_rmse, :sim_valid_rate, :sim_inv_below, :sim_inv_above,
        :safety_margin, :quantiles_json, :error_message
    )
    """
    defaults = {
        "started_at": None,
        "completed_at": None,
        "status": "running",
        "db_path": None,
        "model_path": None,
        "test_ratio": None,
        "filter_regions_json": _json_dumps([]),
        "filter_work_types_json": _json_dumps([]),
        "date_start": None,
        "date_end": None,
        "raw_training_rows": 0,
        "prepared_rows": 0,
        "n_train": 0,
        "n_test": 0,
        "test_mae": None,
        "test_rmse": None,
        "sim_valid_rate": None,
        "sim_inv_below": None,
        "sim_inv_above": None,
        "safety_margin": None,
        "quantiles_json": _json_dumps([]),
        "error_message": None,
    }
    payload = defaults | record
    if "filter_regions_json" not in record and "filter_regions" in record:
        payload["filter_regions_json"] = _json_dumps(record.get("filter_regions") or [])
    if "filter_work_types_json" not in record and "filter_work_types" in record:
        payload["filter_work_types_json"] = _json_dumps(record.get("filter_work_types") or [])
    if "quantiles_json" not in record and "quantiles" in record:
        payload["quantiles_json"] = _json_dumps(record.get("quantiles") or [])
    cursor = conn.execute(sql, payload)
    return int(cursor.lastrowid)


def update_train_run(conn: sqlite3.Connection, run_id: int, record: dict) -> None:
    """Update a train-run metadata row."""
    allowed_fields = {
        "completed_at",
        "status",
        "raw_training_rows",
        "prepared_rows",
        "n_train",
        "n_test",
        "test_mae",
        "test_rmse",
        "sim_valid_rate",
        "sim_inv_below",
        "sim_inv_above",
        "safety_margin",
        "quantiles_json",
        "error_message",
    }
    updates = {key: value for key, value in record.items() if key in allowed_fields}
    if "quantiles" in record and "quantiles_json" not in updates:
        updates["quantiles_json"] = _json_dumps(record["quantiles"])
    if not updates:
        return
    assignments = ", ".join(f"{key} = :{key}" for key in updates)
    params = updates | {"run_id": run_id}
    conn.execute(f"UPDATE train_runs SET {assignments} WHERE id = :run_id", params)


def _decode_build_run_row(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a build-run SQLite row into a Python dictionary."""
    payload = dict(row)
    payload["filter_regions"] = _json_loads(payload.pop("filter_regions_json", None)) or []
    return payload


def _decode_train_run_row(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a train-run SQLite row into a Python dictionary."""
    payload = dict(row)
    payload["filter_regions"] = _json_loads(payload.pop("filter_regions_json", None)) or []
    payload["filter_work_types"] = _json_loads(payload.pop("filter_work_types_json", None)) or []
    payload["quantiles"] = _json_loads(payload.pop("quantiles_json", None)) or []
    return payload


def get_latest_build_run(conn: sqlite3.Connection) -> Optional[dict]:
    """Return the most recent build-run metadata row."""
    row = conn.execute(
        "SELECT * FROM build_runs ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if not row:
        return None
    return _decode_build_run_row(row)


def get_latest_train_run(conn: sqlite3.Connection) -> Optional[dict]:
    """Return the most recent train-run metadata row."""
    row = conn.execute(
        "SELECT * FROM train_runs ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if not row:
        return None
    return _decode_train_run_row(row)


def list_build_runs(conn: sqlite3.Connection, limit: int = 20) -> list[dict]:
    """Return recent build-run metadata rows, newest first."""
    rows = conn.execute(
        """
        SELECT *
        FROM build_runs
        ORDER BY id DESC
        LIMIT ?
        """,
        (int(limit),),
    ).fetchall()
    return [_decode_build_run_row(row) for row in rows]


def list_train_runs(conn: sqlite3.Connection, limit: int = 20) -> list[dict]:
    """Return recent train-run metadata rows, newest first."""
    rows = conn.execute(
        """
        SELECT *
        FROM train_runs
        ORDER BY id DESC
        LIMIT ?
        """,
        (int(limit),),
    ).fetchall()
    return [_decode_train_run_row(row) for row in rows]


def _build_report_snapshot_summary(report_type: str, report: dict) -> dict[str, Any]:
    """Extract a compact summary payload for later history views."""
    warnings = report.get("warnings", [])
    if report_type == "quality":
        totals = report.get("totals", {})
        training = report.get("training", {})
        anomalies = report.get("anomalies", {})
        recent_runs = report.get("recent_runs", {})
        return {
            "tenders": totals.get("tenders", 0),
            "training_ready_rows": training.get("ready_rows", 0),
            "warning_count": len(warnings),
            "anomaly_count": int(sum(anomalies.values())) if anomalies else 0,
            "latest_build_status": (recent_runs.get("build") or {}).get("status"),
            "latest_train_status": (recent_runs.get("train") or {}).get("status"),
        }

    if report_type == "validation":
        scope = report.get("scope", {})
        calibration = report.get("calibration", {})
        errors = report.get("errors", {})
        backtest = report.get("backtest", {})
        return {
            "evaluated_rows": scope.get("evaluated_rows", 0),
            "warning_count": len(warnings),
            "filter_source": scope.get("filter_source"),
            "q50_coverage": calibration.get("q50_coverage"),
            "interval_20_80_coverage": calibration.get("interval_20_80_coverage"),
            "valid_rate": backtest.get("valid_rate"),
            "p_ratio_mae": errors.get("p_ratio_mae"),
        }

    return {"warning_count": len(warnings)}


def create_report_snapshot(
    conn: sqlite3.Connection,
    report_type: str,
    report: dict,
    db_path: Optional[str] = None,
    model_path: Optional[str] = None,
    label: Optional[str] = None,
    params: Optional[dict] = None,
) -> int:
    """Persist a generated report so operators can compare snapshots later."""
    if report_type not in {"quality", "validation"}:
        raise ValueError(f"Unsupported report snapshot type: {report_type}")

    source_build_run_id = None
    source_train_run_id = None
    if report_type == "quality":
        recent_runs = report.get("recent_runs", {})
        source_build_run_id = (recent_runs.get("build") or {}).get("id")
        source_train_run_id = (recent_runs.get("train") or {}).get("id")
    elif report_type == "validation":
        source_train_run_id = (report.get("recent_train_run") or {}).get("id")

    payload = {
        "report_type": report_type,
        "generated_at": report.get("generated_at"),
        "db_path": db_path,
        "model_path": model_path,
        "label": label,
        "params_json": _json_dumps(params or {}),
        "summary_json": _json_dumps(_build_report_snapshot_summary(report_type, report)),
        "report_json": _json_dumps(report),
        "source_build_run_id": source_build_run_id,
        "source_train_run_id": source_train_run_id,
    }
    cursor = conn.execute(
        """
        INSERT INTO report_snapshots (
            report_type, generated_at, db_path, model_path, label,
            params_json, summary_json, report_json, source_build_run_id, source_train_run_id
        ) VALUES (
            :report_type, :generated_at, :db_path, :model_path, :label,
            :params_json, :summary_json, :report_json, :source_build_run_id, :source_train_run_id
        )
        """,
        payload,
    )
    return int(cursor.lastrowid)


def list_report_snapshots(
    conn: sqlite3.Connection,
    report_type: Optional[str] = None,
    limit: int = 20,
) -> list[dict]:
    """Return persisted report snapshots, newest first."""
    if report_type and report_type not in {"quality", "validation"}:
        raise ValueError(f"Unsupported report snapshot type: {report_type}")

    params: list[Any] = []
    where_sql = ""
    if report_type:
        where_sql = "WHERE report_type = ?"
        params.append(report_type)

    params.append(int(limit))
    rows = conn.execute(
        f"""
        SELECT *
        FROM report_snapshots
        {where_sql}
        ORDER BY id DESC
        LIMIT ?
        """,
        params,
    ).fetchall()

    return [_decode_report_snapshot_row(row) for row in rows]


def _decode_report_snapshot_row(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a report snapshot SQLite row into a Python dictionary."""
    payload = dict(row)
    payload["params"] = _json_loads(payload.pop("params_json", None)) or {}
    payload["summary"] = _json_loads(payload.pop("summary_json", None)) or {}
    payload["report"] = _json_loads(payload.pop("report_json", None)) or {}
    return payload


def get_report_snapshot_by_id(
    conn: sqlite3.Connection,
    snapshot_id: int,
    report_type: Optional[str] = None,
) -> Optional[dict]:
    """Return a specific saved snapshot, optionally filtered by report type."""
    params: list[Any] = [int(snapshot_id)]
    where_sql = "WHERE id = ?"
    if report_type:
        where_sql += " AND report_type = ?"
        params.append(report_type)

    row = conn.execute(
        f"""
        SELECT *
        FROM report_snapshots
        {where_sql}
        LIMIT 1
        """,
        params,
    ).fetchone()
    if not row:
        return None
    return _decode_report_snapshot_row(row)


def get_latest_report_snapshot(
    conn: sqlite3.Connection,
    report_type: str,
) -> Optional[dict]:
    """Return the most recent saved snapshot for a report type."""
    snapshots = list_report_snapshots(conn, report_type=report_type, limit=1)
    return snapshots[0] if snapshots else None


def upsert_tender(conn: sqlite3.Connection, record: dict) -> None:
    """
    Upsert a tender row.

    Existing non-null values are preserved when the new payload is missing that field.
    """
    sql = """
    INSERT INTO tenders (
        notice_no, notice_ord, notice_name, org_name, region, work_type,
        base_amount, open_datetime, est_price, win_bid, second_bid,
        bidders_count, lower_rate, openg_corp_info, raw_progress, updated_at
    ) VALUES (
        :notice_no, :notice_ord, :notice_name, :org_name, :region, :work_type,
        :base_amount, :open_datetime, :est_price, :win_bid, :second_bid,
        :bidders_count, :lower_rate, :openg_corp_info, :raw_progress,
        CURRENT_TIMESTAMP
    )
    ON CONFLICT(notice_no, notice_ord) DO UPDATE SET
        notice_name     = COALESCE(excluded.notice_name,     notice_name),
        org_name        = COALESCE(excluded.org_name,        org_name),
        region          = COALESCE(excluded.region,          region),
        work_type       = COALESCE(excluded.work_type,       work_type),
        base_amount     = COALESCE(excluded.base_amount,     base_amount),
        open_datetime   = COALESCE(excluded.open_datetime,   open_datetime),
        est_price       = COALESCE(excluded.est_price,       est_price),
        win_bid         = COALESCE(excluded.win_bid,         win_bid),
        second_bid      = COALESCE(excluded.second_bid,      second_bid),
        bidders_count   = COALESCE(excluded.bidders_count,   bidders_count),
        lower_rate      = COALESCE(excluded.lower_rate,      lower_rate),
        openg_corp_info = COALESCE(excluded.openg_corp_info, openg_corp_info),
        raw_progress    = COALESCE(excluded.raw_progress,    raw_progress),
        updated_at      = CURRENT_TIMESTAMP
    """
    defaults = {
        "notice_no": None,
        "notice_ord": "000",
        "notice_name": None,
        "org_name": None,
        "region": None,
        "work_type": None,
        "base_amount": None,
        "open_datetime": None,
        "est_price": None,
        "win_bid": None,
        "second_bid": None,
        "bidders_count": None,
        "lower_rate": None,
        "openg_corp_info": None,
        "raw_progress": None,
    }
    defaults.update(record)
    conn.execute(sql, defaults)


def upsert_reserve_price(conn: sqlite3.Connection, record: dict) -> None:
    """Insert a reserve-price row and ignore duplicates by notice/sequence."""
    sql = """
    INSERT OR IGNORE INTO reserve_prices (
        notice_no, notice_ord, bid_clsfc_no, rbid_no,
        seq_no, reserve_price, is_drawn, draw_count
    ) VALUES (
        :notice_no, :notice_ord, :bid_clsfc_no, :rbid_no,
        :seq_no, :reserve_price, :is_drawn, :draw_count
    )
    """
    defaults = {
        "notice_no": None,
        "notice_ord": "000",
        "bid_clsfc_no": "0",
        "rbid_no": "000",
        "seq_no": None,
        "reserve_price": None,
        "is_drawn": 0,
        "draw_count": 0,
    }
    defaults.update(record)
    conn.execute(sql, defaults)


def fetch_training_data(
    conn: sqlite3.Connection,
    filter_regions: Optional[list[str]] = None,
    filter_work_types: Optional[list[str]] = None,
    date_start: Optional[str] = None,
    date_end: Optional[str] = None,
) -> list[dict]:
    """
    Fetch the rows eligible for model training.

    Only rows with both `base_amount` and `est_price` populated are returned.
    """
    conditions: list[str] = [
        "base_amount IS NOT NULL",
        "base_amount > 0",
        "est_price IS NOT NULL",
        "est_price > 0",
    ]
    params: list[Any] = []

    if filter_regions:
        region_clauses = " OR ".join(["region LIKE ?"] * len(filter_regions))
        conditions.append(f"({region_clauses})")
        params.extend(f"%{region}%" for region in filter_regions)

    if filter_work_types:
        work_type_clauses = " OR ".join(["work_type LIKE ?"] * len(filter_work_types))
        conditions.append(f"({work_type_clauses})")
        params.extend(f"%{work_type}%" for work_type in filter_work_types)

    if date_start:
        conditions.append("open_datetime >= ?")
        params.append(str(date_start))

    if date_end:
        end_value = str(date_end)
        if len(end_value) == 10:
            end_value = end_value + " 23:59:59"
        conditions.append("open_datetime <= ?")
        params.append(end_value)

    where = "\n      AND ".join(conditions)
    sql = f"""
    SELECT
        notice_no, notice_ord, notice_name, org_name, region, work_type,
        base_amount, open_datetime, est_price, win_bid, second_bid,
        bidders_count, lower_rate
    FROM tenders
    WHERE {where}
    ORDER BY open_datetime ASC NULLS LAST
    """
    rows = conn.execute(sql, params).fetchall()
    logger.info(
        "fetch_training_data: %d rows (region_filters=%s, work_type_filters=%s, date=%s~%s)",
        len(rows),
        filter_regions or "ALL",
        filter_work_types or "ALL",
        date_start or "-",
        date_end or "-",
    )
    return [dict(row) for row in rows]


def upsert_my_bid(conn: sqlite3.Connection, record: dict) -> int:
    """Insert or update an operator-managed bid decision row."""
    sql = """
    INSERT INTO my_bids (
        notice_no, notice_name, org_name, region, work_type,
        base_amount, lower_rate, bid_deadline, open_datetime,
        my_bid_amount, my_bid_rate, recommended_amt, mc_valid_pct,
        status, memo, updated_at
    ) VALUES (
        :notice_no, :notice_name, :org_name, :region, :work_type,
        :base_amount, :lower_rate, :bid_deadline, :open_datetime,
        :my_bid_amount, :my_bid_rate, :recommended_amt, :mc_valid_pct,
        :status, :memo, CURRENT_TIMESTAMP
    )
    ON CONFLICT(notice_no) DO UPDATE SET
        notice_name     = COALESCE(excluded.notice_name,     notice_name),
        org_name        = COALESCE(excluded.org_name,        org_name),
        region          = COALESCE(excluded.region,          region),
        work_type       = COALESCE(excluded.work_type,       work_type),
        base_amount     = COALESCE(excluded.base_amount,     base_amount),
        lower_rate      = COALESCE(excluded.lower_rate,      lower_rate),
        bid_deadline    = COALESCE(excluded.bid_deadline,    bid_deadline),
        open_datetime   = COALESCE(excluded.open_datetime,   open_datetime),
        my_bid_amount   = COALESCE(excluded.my_bid_amount,   my_bid_amount),
        my_bid_rate     = COALESCE(excluded.my_bid_rate,     my_bid_rate),
        recommended_amt = COALESCE(excluded.recommended_amt, recommended_amt),
        mc_valid_pct    = COALESCE(excluded.mc_valid_pct,    mc_valid_pct),
        status          = COALESCE(excluded.status,          status),
        memo            = COALESCE(excluded.memo,            memo),
        updated_at      = CURRENT_TIMESTAMP
    """
    defaults = {
        "notice_no": None,
        "notice_name": None,
        "org_name": None,
        "region": None,
        "work_type": None,
        "base_amount": None,
        "lower_rate": None,
        "bid_deadline": None,
        "open_datetime": None,
        "my_bid_amount": None,
        "my_bid_rate": None,
        "recommended_amt": None,
        "mc_valid_pct": None,
        "status": "pending",
        "memo": None,
    }
    defaults.update(record)
    cursor = conn.execute(sql, defaults)
    return cursor.lastrowid


def get_my_bids(conn: sqlite3.Connection) -> list[dict]:
    """Return all rows in `my_bids`, newest opening date first."""
    rows = conn.execute(
        "SELECT * FROM my_bids ORDER BY open_datetime DESC NULLS LAST"
    ).fetchall()
    return [dict(row) for row in rows]


def get_my_bid(conn: sqlite3.Connection, notice_no: str) -> Optional[dict]:
    """Return a single tracked bid row by notice number."""
    row = conn.execute(
        "SELECT * FROM my_bids WHERE notice_no = ?",
        (notice_no,),
    ).fetchone()
    return dict(row) if row else None


def get_pending_my_bids(conn: sqlite3.Connection) -> list[dict]:
    """Return pending bids whose opening date has already passed in KST."""
    rows = conn.execute(
        """
        SELECT * FROM my_bids
        WHERE status = 'pending'
          AND open_datetime IS NOT NULL
          AND open_datetime < datetime('now', '+9 hours')
        ORDER BY open_datetime ASC
        """
    ).fetchall()
    return [dict(row) for row in rows]


def update_my_bid_result(
    conn: sqlite3.Connection,
    notice_no: str,
    status: str,
    actual_win_amt: Optional[float] = None,
    actual_lower_amt: Optional[float] = None,
    is_my_win: int = 0,
) -> None:
    """Update the recorded outcome for a tracked bid."""
    conn.execute(
        """
        UPDATE my_bids SET
            status           = ?,
            actual_win_amt   = COALESCE(?, actual_win_amt),
            actual_lower_amt = COALESCE(?, actual_lower_amt),
            is_my_win        = ?,
            updated_at       = CURRENT_TIMESTAMP
        WHERE notice_no = ?
        """,
        (status, actual_win_amt, actual_lower_amt, is_my_win, notice_no),
    )


def delete_my_bid(conn: sqlite3.Connection, bid_id: int) -> None:
    """Delete a tracked bid row by primary key."""
    conn.execute("DELETE FROM my_bids WHERE id = ?", (bid_id,))


def get_db_stats(conn: sqlite3.Connection) -> dict:
    """Return basic repository-level database statistics."""
    stats: dict[str, Any] = {}
    stats["total_tenders"] = conn.execute("SELECT COUNT(*) FROM tenders").fetchone()[0]
    stats["tenders_with_est_price"] = conn.execute(
        "SELECT COUNT(*) FROM tenders WHERE est_price IS NOT NULL"
    ).fetchone()[0]
    stats["tenders_with_win_bid"] = conn.execute(
        "SELECT COUNT(*) FROM tenders WHERE win_bid IS NOT NULL"
    ).fetchone()[0]
    stats["total_reserve_prices"] = conn.execute(
        "SELECT COUNT(*) FROM reserve_prices"
    ).fetchone()[0]
    row = conn.execute(
        "SELECT MIN(open_datetime), MAX(open_datetime) FROM tenders WHERE open_datetime IS NOT NULL"
    ).fetchone()
    stats["open_dt_min"], stats["open_dt_max"] = row[0], row[1]
    return stats
