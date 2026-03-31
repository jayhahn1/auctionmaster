"""SQLite schema and data-access helpers for AuctionMaster."""

from __future__ import annotations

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
    logger.info("DB initialized: %s", db_path)


def init_my_bids(db_path: str = DB_PATH) -> None:
    """Initialize only the `my_bids` table."""
    with db_session(db_path) as conn:
        conn.executescript(MY_BIDS_SCHEMA_SQL)
    logger.info("my_bids initialized: %s", db_path)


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
