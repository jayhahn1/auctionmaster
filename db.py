"""
db.py
=====
SQLite 스키마 정의 및 CRUD 헬퍼 함수.

테이블:
  tenders        – 공고 1건 단위 메인 데이터
  reserve_prices – 복수예비가격 (공고당 최대 15건)
  my_bids        – 내 투찰 이력 (등록/결과 추적)
"""

import sqlite3
import logging
from contextlib import contextmanager
from typing import Any, Generator, List, Optional

from config import DB_PATH

logger = logging.getLogger(__name__)

# ─── DDL ──────────────────────────────────────────────────────────────────────
SCHEMA_SQL = """
-- 입찰 공고 메인 테이블
CREATE TABLE IF NOT EXISTS tenders (
    notice_no        TEXT    NOT NULL,          -- 입찰공고번호
    notice_ord       TEXT    NOT NULL,          -- 입찰공고차수
    notice_name      TEXT,                      -- 입찰공고명
    org_name         TEXT,                      -- 공고기관명(ntceInsttNm) 또는 수요기관명
    region           TEXT,                      -- 공사현장 지역명 (파생 또는 API)
    work_type        TEXT,                      -- 주공종명 (mainCnsttyNm)
    base_amount      REAL,                      -- 기초금액 (bssamt, 원)
    open_datetime    TEXT,                      -- 개찰일시 (ISO 형식)
    est_price        REAL,                      -- 예정가격 (plnprc, 원) ← 핵심 목표변수의 분자
    win_bid          REAL,                      -- 최종낙찰금액 (sucsfbidAmt, 원)
    second_bid       REAL,                      -- 2순위 투찰금액 (API에서 미제공 시 NULL)
    bidders_count    INTEGER,                   -- 참가업체수 (prtcptCnum)
    lower_rate       REAL,                      -- 낙찰하한율 (sucsfbidLwltRate, %)
    openg_corp_info  TEXT,                      -- 개찰업체정보 원문 ("업체명^bizno^대표자^금액^율")
    raw_progress     TEXT,                      -- 개찰완료/유찰/재입찰
    created_at       TEXT    DEFAULT CURRENT_TIMESTAMP,
    updated_at       TEXT    DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (notice_no, notice_ord)
);

-- 복수예비가격 상세 테이블 (공고 1건에 최대 15건)
CREATE TABLE IF NOT EXISTS reserve_prices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    notice_no       TEXT    NOT NULL,
    notice_ord      TEXT    NOT NULL,
    bid_clsfc_no    TEXT,                       -- 입찰분류번호
    rbid_no         TEXT,                       -- 재입찰번호
    seq_no          INTEGER,                    -- 복수예가순번 (1~15)
    reserve_price   REAL,                       -- 기초예정가격 (bsisPlnprc, 원)
    is_drawn        INTEGER DEFAULT 0,          -- 추첨여부 (drwtYn: Y=1)
    draw_count      INTEGER DEFAULT 0,          -- 추첨횟수 (drwtNum)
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

# ─── 연결 관리 ────────────────────────────────────────────────────────────────

def get_connection(db_path: str = DB_PATH) -> sqlite3.Connection:
    """WAL 모드, Row Factory 설정 포함 연결 반환."""
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


@contextmanager
def db_session(db_path: str = DB_PATH) -> Generator[sqlite3.Connection, None, None]:
    """
    커밋/롤백을 자동 처리하는 컨텍스트 매니저.

    Usage:
        with db_session() as conn:
            conn.execute(...)
    """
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
    """테이블과 인덱스를 생성합니다 (이미 존재하면 무시)."""
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.executescript(MY_BIDS_SCHEMA_SQL)
    logger.info("DB initialized: %s", db_path)


# ─── CRUD 헬퍼 ────────────────────────────────────────────────────────────────

def upsert_tender(conn: sqlite3.Connection, record: dict) -> None:
    """
    tenders 테이블 UPSERT.
    기존 레코드가 있으면 NULL이 아닌 신규값으로만 덮어씁니다 (COALESCE 전략).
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
    # Provide defaults for missing keys
    defaults = {
        "notice_no": None, "notice_ord": "000", "notice_name": None,
        "org_name": None, "region": None, "work_type": None,
        "base_amount": None, "open_datetime": None, "est_price": None,
        "win_bid": None, "second_bid": None, "bidders_count": None,
        "lower_rate": None, "openg_corp_info": None, "raw_progress": None,
    }
    defaults.update(record)
    conn.execute(sql, defaults)


def upsert_reserve_price(conn: sqlite3.Connection, record: dict) -> None:
    """
    reserve_prices 테이블 INSERT OR IGNORE.
    동일 (notice_no, notice_ord, seq_no)는 중복 삽입하지 않습니다.
    """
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
        "notice_no": None, "notice_ord": "000",
        "bid_clsfc_no": "0", "rbid_no": "000",
        "seq_no": None, "reserve_price": None,
        "is_drawn": 0, "draw_count": 0,
    }
    defaults.update(record)
    conn.execute(sql, defaults)


def fetch_training_data(
    conn: sqlite3.Connection,
    filter_regions: Optional[List[str]] = None,
    filter_work_types: Optional[List[str]] = None,
    date_start: Optional[str] = None,
    date_end: Optional[str] = None,
) -> list[dict]:
    """
    모델 학습에 사용할 유효 레코드를 반환합니다.
    기본 조건: base_amount > 0, est_price > 0.

    Parameters
    ----------
    filter_regions    : 지역 키워드 목록 (예: ["경기"]).  None/빈 리스트 = 전체.
                        region 컬럼에 키워드를 LIKE 검색합니다.
    filter_work_types : 공종명 키워드 목록 (예: ["조경시설물설치공사업"]).
                        work_type 컬럼에 LIKE 검색합니다.
                        (enrich_notices=True 로 수집한 경우에만 유효)
    date_start        : 개찰일시 하한 (예: "2023-01-01").  None = 제한 없음.
    date_end          : 개찰일시 상한 (예: "2023-01-31").  None = 제한 없음.
                        날짜만 넘기면 자동으로 " 23:59:59" 를 붙여 해당 일 전체를 포함합니다.
    """
    conditions: list[str] = [
        "base_amount IS NOT NULL",
        "base_amount  > 0",
        "est_price    IS NOT NULL",
        "est_price    > 0",
    ]
    params: list[Any] = []

    # 지역 필터 (OR 조건 – 키워드 중 하나 포함)
    if filter_regions:
        region_clauses = " OR ".join(["region LIKE ?"] * len(filter_regions))
        conditions.append(f"({region_clauses})")
        params.extend(f"%{r}%" for r in filter_regions)

    # 공종 필터 (OR 조건)
    if filter_work_types:
        wt_clauses = " OR ".join(["work_type LIKE ?"] * len(filter_work_types))
        conditions.append(f"({wt_clauses})")
        params.extend(f"%{w}%" for w in filter_work_types)

    # 날짜 범위 필터
    if date_start:
        conditions.append("open_datetime >= ?")
        params.append(str(date_start))
    if date_end:
        # 날짜 문자열(10자)이면 해당 일의 끝까지 포함
        end_val = str(date_end)
        if len(end_val) == 10:
            end_val = end_val + " 23:59:59"
        conditions.append("open_datetime <= ?")
        params.append(end_val)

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
        "fetch_training_data: %d rows  (filter_regions=%s, filter_work_types=%s, date=%s~%s)",
        len(rows),
        filter_regions or "전체",
        filter_work_types or "전체",
        date_start or "-",
        date_end or "-",
    )
    return [dict(r) for r in rows]


# ─── my_bids 스키마 ───────────────────────────────────────────────────────────

MY_BIDS_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS my_bids (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    notice_no        TEXT    NOT NULL UNIQUE,   -- 입찰공고번호
    notice_name      TEXT,                      -- 공고명
    org_name         TEXT,                      -- 발주기관명
    region           TEXT,                      -- 지역
    work_type        TEXT,                      -- 업종(공종)
    base_amount      REAL,                      -- 기초금액 (원)
    lower_rate       REAL,                      -- 낙찰하한율 (%)
    bid_deadline     TEXT,                      -- 입찰 마감일시
    open_datetime    TEXT,                      -- 개찰예정일시
    my_bid_amount    REAL,                      -- 내 투찰금액 (원)
    my_bid_rate      REAL,                      -- 내 투찰율 (%)
    recommended_amt  REAL,                      -- 시스템 추천 투찰가
    mc_valid_pct     REAL,                      -- 추천 시 Monte Carlo 유효확률
    status           TEXT    DEFAULT 'pending', -- pending / won / lost / invalid
    actual_win_amt   REAL,                      -- 실제 낙찰금액 (결과 확인 후)
    actual_lower_amt REAL,                      -- 실제 하한금액 (결과 확인 후)
    is_my_win        INTEGER DEFAULT 0,         -- 내가 낙찰 여부 (1=낙찰)
    memo             TEXT,                      -- 메모
    registered_at    TEXT    DEFAULT CURRENT_TIMESTAMP,
    updated_at       TEXT    DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_mybids_status
    ON my_bids(status);
CREATE INDEX IF NOT EXISTS idx_mybids_open
    ON my_bids(open_datetime);
"""


def init_my_bids(db_path: str = DB_PATH) -> None:
    """my_bids 테이블을 생성합니다 (이미 존재하면 무시)."""
    with db_session(db_path) as conn:
        conn.executescript(MY_BIDS_SCHEMA_SQL)
    logger.info("my_bids initialized: %s", db_path)


def upsert_my_bid(conn: sqlite3.Connection, record: dict) -> int:
    """
    my_bids 테이블에 투찰 정보를 등록 또는 업데이트합니다.
    notice_no가 UNIQUE이므로 재등록 시 기존 레코드를 덮어씁니다.
    반환: rowid
    """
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
        "notice_no": None, "notice_name": None, "org_name": None,
        "region": None, "work_type": None, "base_amount": None,
        "lower_rate": None, "bid_deadline": None, "open_datetime": None,
        "my_bid_amount": None, "my_bid_rate": None,
        "recommended_amt": None, "mc_valid_pct": None,
        "status": "pending", "memo": None,
    }
    defaults.update(record)
    cursor = conn.execute(sql, defaults)
    return cursor.lastrowid


def get_my_bids(conn: sqlite3.Connection) -> list[dict]:
    """모든 my_bids 레코드를 개찰예정일시 내림차순으로 반환합니다."""
    rows = conn.execute("""
        SELECT * FROM my_bids ORDER BY open_datetime DESC NULLS LAST
    """).fetchall()
    return [dict(r) for r in rows]


def get_my_bid(conn: sqlite3.Connection, notice_no: str) -> Optional[dict]:
    """공고번호로 my_bid 단건 조회."""
    row = conn.execute(
        "SELECT * FROM my_bids WHERE notice_no = ?", (notice_no,)
    ).fetchone()
    return dict(row) if row else None


def get_pending_my_bids(conn: sqlite3.Connection) -> list[dict]:
    """status='pending'이고 open_datetime이 과거인 레코드만 반환합니다."""
    rows = conn.execute("""
        SELECT * FROM my_bids
        WHERE status = 'pending'
          AND open_datetime IS NOT NULL
          AND open_datetime < datetime('now', '+9 hours')
        ORDER BY open_datetime ASC
    """).fetchall()
    return [dict(r) for r in rows]


def update_my_bid_result(
    conn: sqlite3.Connection,
    notice_no: str,
    status: str,
    actual_win_amt: Optional[float] = None,
    actual_lower_amt: Optional[float] = None,
    is_my_win: int = 0,
) -> None:
    """투찰 결과를 업데이트합니다."""
    conn.execute("""
        UPDATE my_bids SET
            status          = ?,
            actual_win_amt  = COALESCE(?, actual_win_amt),
            actual_lower_amt = COALESCE(?, actual_lower_amt),
            is_my_win       = ?,
            updated_at      = CURRENT_TIMESTAMP
        WHERE notice_no = ?
    """, (status, actual_win_amt, actual_lower_amt, is_my_win, notice_no))


def delete_my_bid(conn: sqlite3.Connection, bid_id: int) -> None:
    """my_bid 레코드를 삭제합니다."""
    conn.execute("DELETE FROM my_bids WHERE id = ?", (bid_id,))


def get_db_stats(conn: sqlite3.Connection) -> dict:
    """DB 현황 요약 반환."""
    stats = {}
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
