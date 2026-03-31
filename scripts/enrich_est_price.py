"""
enrich_est_price.py
===================
openg_corp_info ?꾨뱶???닿릿 ?ъ같瑜???濡?est_price(?덉젙媛寃?瑜???궛?섏뿬
DB???낅뜲?댄듃?⑸땲??  API ?몄텧 ?놁씠 利됱떆 ?꾨즺?⑸땲??

??궛 怨듭떇:
    est_price = ?ъ같湲덉븸 첨 (?ъ같瑜?첨 100)

寃利?寃곌낵: 2023??1???ㅼ륫媛??鍮??ㅼ감??0.00% (?꾨꼍 ?쇱튂)

?댁쑀: ?ъ같瑜?= ?ъ같湲덉븸 / ?덉젙媛寃?횞 100  ?? ?덉젙媛寃?= ?ъ같湲덉븸 / (?ъ같瑜?100)
      ?대뒓 ?낆껜???곗씠?곕? ?⑤룄 ?숈씪???덉젙媛寃⑹씠 ?섏샂.
"""

import sqlite3
import logging
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
from auctionmaster.config import DB_PATH

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(str(REPO_ROOT / "enrich_est_price.log")),
    ],
)
logger = logging.getLogger(__name__)


# ?? ?좏슚 P_ratio 踰붿쐞 (??踰붿쐞 踰쀬뼱?섎㈃ ?댁긽媛믪쑝濡??먭린) ????????????????????
P_RATIO_MIN = 0.60
P_RATIO_MAX = 1.10


def _parse_est_from_corp_info(corp_info: str) -> float | None:
    """
    openg_corp_info 臾몄옄?댁뿉???덉젙媛寃⑹쓣 ??궛?⑸땲??

    ?뺤떇: "?낆껜紐??ъ뾽?먮쾲????쒖옄^?ъ같湲덉븸^?ъ같瑜??낆껜紐?..."
    ?덉떆: "吏?깃굔?ㅼ궛??5138115463^源?뱁샇^297829000^87.81|..."

    ?ъ같瑜좎? ?ъ같湲덉븸/?덉젙媛寃㈒?00 ?대?濡?
        ?덉젙媛寃?= ?ъ같湲덉븸 / (?ъ같瑜?/ 100)
    """
    if not corp_info:
        return None
    try:
        first = corp_info.split("|")[0].strip()
        parts = first.split("^")
        if len(parts) < 5:
            return None

        bid_amt  = float(parts[3].replace(",", "").strip())
        bid_rate = float(parts[4].replace(",", "").replace("%", "").strip())

        if bid_rate <= 0 or bid_rate > 100 or bid_amt <= 0:
            return None

        est = bid_amt / (bid_rate / 100.0)
        return est if est > 0 else None

    except (ValueError, IndexError, ZeroDivisionError):
        return None


def run(db_path: str = DB_PATH) -> dict:
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    # est_price ?녿뒗??openg_corp_info ?덈뒗 ?덉퐫??
    rows = conn.execute("""
        SELECT notice_no, notice_ord, open_datetime,
               openg_corp_info
        FROM tenders
        WHERE (est_price IS NULL OR est_price = 0)
          AND  openg_corp_info IS NOT NULL
          AND  openg_corp_info != ''
        ORDER BY open_datetime
    """).fetchall()

    total   = len(rows)
    updated = 0
    skipped = 0
    invalid = 0

    logger.info("Est price reconstruction target: %d records", total)

    for row in rows:
        est = _parse_est_from_corp_info(row["openg_corp_info"])

        if est is None:
            skipped += 1
            continue

        # 湲곗큹湲덉븸???덉쑝硫?P_ratio 踰붿쐞 寃??
        ba_row = conn.execute(
            "SELECT base_amount FROM tenders WHERE notice_no=? AND notice_ord=?",
            (row["notice_no"], row["notice_ord"])
        ).fetchone()
        ba = ba_row["base_amount"] if ba_row else None
        if ba and ba > 0:
            ratio = est / ba
            if not (P_RATIO_MIN <= ratio <= P_RATIO_MAX):
                invalid += 1
                continue

        conn.execute("""
            UPDATE tenders
            SET est_price  = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE notice_no = ? AND notice_ord = ?
        """, (est, row["notice_no"], row["notice_ord"]))
        updated += 1

    conn.commit()
    conn.close()

    logger.info("?" * 50)
    logger.info(
        "Complete | updated=%d skipped=%d invalid=%d total=%d",
        updated, skipped, invalid, total,
    )
    return {"updated": updated, "skipped": skipped, "invalid": invalid, "total": total}


if __name__ == "__main__":
    r = run()
    print()
    print("=" * 50)
    print("  est_price reconstruction complete")
    print(f"  updated: {r['updated']:,}")
    print(f"  skipped: {r['skipped']:,}")
    print(f"  invalid: {r['invalid']:,}")
    print("=" * 50)


