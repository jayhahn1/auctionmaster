"""
db.py
=====
SQLite ?ㅽ궎留??뺤쓽 諛?CRUD ?ы띁 ?⑥닔.

?뚯씠釉?
  tenders        ??怨듦퀬 1嫄??⑥쐞 硫붿씤 ?곗씠??
  reserve_prices ??蹂듭닔?덈퉬媛寃?(怨듦퀬??理쒕? 15嫄?
  my_bids        ?????ъ같 ?대젰 (?깅줉/寃곌낵 異붿쟻)
"""

import sqlite3
import logging
from contextlib import contextmanager
from typing import Any, Generator, List, Optional

from auctionmaster.config import DB_PATH

logger = logging.getLogger(__name__)

# ??? DDL ??????????????????????????????????????????????????????????????????????
SCHEMA_SQL = """
-- ?낆같 怨듦퀬 硫붿씤 ?뚯씠釉?
CREATE TABLE IF NOT EXISTS tenders (
    notice_no        TEXT    NOT NULL,          -- ?낆같怨듦퀬踰덊샇
    notice_ord       TEXT    NOT NULL,          -- ?낆같怨듦퀬李⑥닔
    notice_name      TEXT,                      -- ?낆같怨듦퀬紐?
    org_name         TEXT,                      -- 怨듦퀬湲곌?紐?ntceInsttNm) ?먮뒗 ?섏슂湲곌?紐?
    region           TEXT,                      -- 怨듭궗?꾩옣 吏??챸 (?뚯깮 ?먮뒗 API)
    work_type        TEXT,                      -- 二쇨났醫낅챸 (mainCnsttyNm)
    base_amount      REAL,                      -- 湲곗큹湲덉븸 (bssamt, ??
    open_datetime    TEXT,                      -- 媛쒖같?쇱떆 (ISO ?뺤떇)
    est_price        REAL,                      -- ?덉젙媛寃?(plnprc, ?? ???듭떖 紐⑺몴蹂?섏쓽 遺꾩옄
    win_bid          REAL,                      -- 理쒖쥌?숈같湲덉븸 (sucsfbidAmt, ??
    second_bid       REAL,                      -- 2?쒖쐞 ?ъ같湲덉븸 (API?먯꽌 誘몄젣怨???NULL)
    bidders_count    INTEGER,                   -- 李멸??낆껜??(prtcptCnum)
    lower_rate       REAL,                      -- ?숈같?섑븳??(sucsfbidLwltRate, %)
    openg_corp_info  TEXT,                      -- 媛쒖같?낆껜?뺣낫 ?먮Ц ("?낆껜紐?bizno^??쒖옄^湲덉븸^??)
    raw_progress     TEXT,                      -- 媛쒖같?꾨즺/?좎같/?ъ엯李?
    created_at       TEXT    DEFAULT CURRENT_TIMESTAMP,
    updated_at       TEXT    DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (notice_no, notice_ord)
);

-- 蹂듭닔?덈퉬媛寃??곸꽭 ?뚯씠釉?(怨듦퀬 1嫄댁뿉 理쒕? 15嫄?
CREATE TABLE IF NOT EXISTS reserve_prices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    notice_no       TEXT    NOT NULL,
    notice_ord      TEXT    NOT NULL,
    bid_clsfc_no    TEXT,                       -- ?낆같遺꾨쪟踰덊샇
    rbid_no         TEXT,                       -- ?ъ엯李곕쾲??
    seq_no          INTEGER,                    -- 蹂듭닔?덇??쒕쾲 (1~15)
    reserve_price   REAL,                       -- 湲곗큹?덉젙媛寃?(bsisPlnprc, ??
    is_drawn        INTEGER DEFAULT 0,          -- 異붿꺼?щ? (drwtYn: Y=1)
    draw_count      INTEGER DEFAULT 0,          -- 異붿꺼?잛닔 (drwtNum)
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

# ??? ?곌껐 愿由?????????????????????????????????????????????????????????????????

def get_connection(db_path: str = DB_PATH) -> sqlite3.Connection:
    """WAL 紐⑤뱶, Row Factory ?ㅼ젙 ?ы븿 ?곌껐 諛섑솚."""
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


@contextmanager
def db_session(db_path: str = DB_PATH) -> Generator[sqlite3.Connection, None, None]:
    """
    而ㅻ컠/濡ㅻ갚???먮룞 泥섎━?섎뒗 而⑦뀓?ㅽ듃 留ㅻ땲?.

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
    """?뚯씠釉붽낵 ?몃뜳?ㅻ? ?앹꽦?⑸땲??(?대? 議댁옱?섎㈃ 臾댁떆)."""
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.executescript(MY_BIDS_SCHEMA_SQL)
    logger.info("DB initialized: %s", db_path)


# ??? CRUD ?ы띁 ????????????????????????????????????????????????????????????????

def upsert_tender(conn: sqlite3.Connection, record: dict) -> None:
    """
    tenders ?뚯씠釉?UPSERT.
    湲곗〈 ?덉퐫?쒓? ?덉쑝硫?NULL???꾨땶 ?좉퇋媛믪쑝濡쒕쭔 ??뼱?곷땲??(COALESCE ?꾨왂).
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
    reserve_prices ?뚯씠釉?INSERT OR IGNORE.
    ?숈씪 (notice_no, notice_ord, seq_no)??以묐났 ?쎌엯?섏? ?딆뒿?덈떎.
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
    紐⑤뜽 ?숈뒿???ъ슜???좏슚 ?덉퐫?쒕? 諛섑솚?⑸땲??
    湲곕낯 議곌굔: base_amount > 0, est_price > 0.

    Parameters
    ----------
    filter_regions    : 吏???ㅼ썙??紐⑸줉 (?? ["寃쎄린"]).  None/鍮?由ъ뒪??= ?꾩껜.
                        region 而щ읆???ㅼ썙?쒕? LIKE 寃?됲빀?덈떎.
    filter_work_types : 怨듭쥌紐??ㅼ썙??紐⑸줉 (?? ["議곌꼍?쒖꽕臾쇱꽕移섍났?ъ뾽"]).
                        work_type 而щ읆??LIKE 寃?됲빀?덈떎.
                        (enrich_notices=True 濡??섏쭛??寃쎌슦?먮쭔 ?좏슚)
    date_start        : 媛쒖같?쇱떆 ?섑븳 (?? "2023-01-01").  None = ?쒗븳 ?놁쓬.
    date_end          : 媛쒖같?쇱떆 ?곹븳 (?? "2023-01-31").  None = ?쒗븳 ?놁쓬.
                        ?좎쭨留??섍린硫??먮룞?쇰줈 " 23:59:59" 瑜?遺숈뿬 ?대떦 ???꾩껜瑜??ы븿?⑸땲??
    """
    conditions: list[str] = [
        "base_amount IS NOT NULL",
        "base_amount  > 0",
        "est_price    IS NOT NULL",
        "est_price    > 0",
    ]
    params: list[Any] = []

    # 吏???꾪꽣 (OR 議곌굔 ???ㅼ썙??以??섎굹 ?ы븿)
    if filter_regions:
        region_clauses = " OR ".join(["region LIKE ?"] * len(filter_regions))
        conditions.append(f"({region_clauses})")
        params.extend(f"%{r}%" for r in filter_regions)

    # 怨듭쥌 ?꾪꽣 (OR 議곌굔)
    if filter_work_types:
        wt_clauses = " OR ".join(["work_type LIKE ?"] * len(filter_work_types))
        conditions.append(f"({wt_clauses})")
        params.extend(f"%{w}%" for w in filter_work_types)

    # ?좎쭨 踰붿쐞 ?꾪꽣
    if date_start:
        conditions.append("open_datetime >= ?")
        params.append(str(date_start))
    if date_end:
        # ?좎쭨 臾몄옄??10???대㈃ ?대떦 ?쇱쓽 ?앷퉴吏 ?ы븿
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
        filter_regions or "?꾩껜",
        filter_work_types or "?꾩껜",
        date_start or "-",
        date_end or "-",
    )
    return [dict(r) for r in rows]


# ??? my_bids ?ㅽ궎留????????????????????????????????????????????????????????????

MY_BIDS_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS my_bids (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    notice_no        TEXT    NOT NULL UNIQUE,   -- ?낆같怨듦퀬踰덊샇
    notice_name      TEXT,                      -- 怨듦퀬紐?
    org_name         TEXT,                      -- 諛쒖＜湲곌?紐?
    region           TEXT,                      -- 吏??
    work_type        TEXT,                      -- ?낆쥌(怨듭쥌)
    base_amount      REAL,                      -- 湲곗큹湲덉븸 (??
    lower_rate       REAL,                      -- ?숈같?섑븳??(%)
    bid_deadline     TEXT,                      -- ?낆같 留덇컧?쇱떆
    open_datetime    TEXT,                      -- 媛쒖같?덉젙?쇱떆
    my_bid_amount    REAL,                      -- ???ъ같湲덉븸 (??
    my_bid_rate      REAL,                      -- ???ъ같??(%)
    recommended_amt  REAL,                      -- ?쒖뒪??異붿쿇 ?ъ같媛
    mc_valid_pct     REAL,                      -- 異붿쿇 ??Monte Carlo ?좏슚?뺣쪧
    status           TEXT    DEFAULT 'pending', -- pending / won / lost / invalid
    actual_win_amt   REAL,                      -- ?ㅼ젣 ?숈같湲덉븸 (寃곌낵 ?뺤씤 ??
    actual_lower_amt REAL,                      -- ?ㅼ젣 ?섑븳湲덉븸 (寃곌낵 ?뺤씤 ??
    is_my_win        INTEGER DEFAULT 0,         -- ?닿? ?숈같 ?щ? (1=?숈같)
    memo             TEXT,                      -- 硫붾え
    registered_at    TEXT    DEFAULT CURRENT_TIMESTAMP,
    updated_at       TEXT    DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_mybids_status
    ON my_bids(status);
CREATE INDEX IF NOT EXISTS idx_mybids_open
    ON my_bids(open_datetime);
"""


def init_my_bids(db_path: str = DB_PATH) -> None:
    """my_bids ?뚯씠釉붿쓣 ?앹꽦?⑸땲??(?대? 議댁옱?섎㈃ 臾댁떆)."""
    with db_session(db_path) as conn:
        conn.executescript(MY_BIDS_SCHEMA_SQL)
    logger.info("my_bids initialized: %s", db_path)


def upsert_my_bid(conn: sqlite3.Connection, record: dict) -> int:
    """
    my_bids ?뚯씠釉붿뿉 ?ъ같 ?뺣낫瑜??깅줉 ?먮뒗 ?낅뜲?댄듃?⑸땲??
    notice_no媛 UNIQUE?대?濡??щ벑濡???湲곗〈 ?덉퐫?쒕? ??뼱?곷땲??
    諛섑솚: rowid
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
    """紐⑤뱺 my_bids ?덉퐫?쒕? 媛쒖같?덉젙?쇱떆 ?대┝李⑥닚?쇰줈 諛섑솚?⑸땲??"""
    rows = conn.execute("""
        SELECT * FROM my_bids ORDER BY open_datetime DESC NULLS LAST
    """).fetchall()
    return [dict(r) for r in rows]


def get_my_bid(conn: sqlite3.Connection, notice_no: str) -> Optional[dict]:
    """怨듦퀬踰덊샇濡?my_bid ?④굔 議고쉶."""
    row = conn.execute(
        "SELECT * FROM my_bids WHERE notice_no = ?", (notice_no,)
    ).fetchone()
    return dict(row) if row else None


def get_pending_my_bids(conn: sqlite3.Connection) -> list[dict]:
    """status='pending'?닿퀬 open_datetime??怨쇨굅???덉퐫?쒕쭔 諛섑솚?⑸땲??"""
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
    """?ъ같 寃곌낵瑜??낅뜲?댄듃?⑸땲??"""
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
    """my_bid ?덉퐫?쒕? ??젣?⑸땲??"""
    conn.execute("DELETE FROM my_bids WHERE id = ?", (bid_id,))


def get_db_stats(conn: sqlite3.Connection) -> dict:
    """DB ?꾪솴 ?붿빟 諛섑솚."""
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

