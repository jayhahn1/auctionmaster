"""
supplement_enrich.py
====================
est_price 蹂댁쑀 ?덉퐫?쒖쓽 work_type / lower_rate / base_amount 蹂댁셿 ?섏쭛.

諛⑸쾿: DB?먯꽌 est_price???덉?留?work_type??NULL??怨듦퀬踰덊샇瑜?議고쉶????
     ?낆같怨듦퀬 API(inqryDiv=2: 怨듦퀬踰덊샇蹂?濡?媛쒕퀎 議고쉶 ??UPSERT.
     ???좎쭨踰붿쐞 mismatch 臾몄젣 ?놁씠 ?뺥솗?섍쾶 留ㅼ묶.

?ㅽ뻾:
    python3 supplement_enrich.py          # ?ш렇?쇱슫??
    nohup python3 supplement_enrich.py > /dev/null 2>&1 &   # 諛깃렇?쇱슫??
"""

import logging
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ??? ?ㅼ젙 ?????????????????????????????????????????????????????????????????????
REPO_ROOT  = Path(__file__).resolve().parents[1]
DB_PATH      = str(REPO_ROOT / "g2b_data.db")
LOG_FILE     = REPO_ROOT / "supplement_enrich.log"
KST          = timezone(timedelta(hours=9))
REQUEST_DELAY = 0.5   # 怨듦퀬踰덊샇???붿껌 媛꾧꺽 (珥?
RETRY_SECS   = 300    # API ?ㅽ뙣 chunk ?ъ떆???湲?(珥?

# ??? 濡쒓퉭 ?????????????????????????????????????????????????????????????????????
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(str(LOG_FILE), encoding="utf-8"),
    ],
)
logger = logging.getLogger("supplement")


def get_target_notice_nos() -> list[str]:
    """est_price ?덇퀬 work_type ??NULL??怨듦퀬踰덊샇 紐⑸줉 諛섑솚."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        SELECT DISTINCT notice_no FROM tenders
        WHERE base_amount > 0 AND est_price > 0
          AND (work_type IS NULL OR work_type = '')
        ORDER BY notice_no
    """)
    nos = [r[0] for r in c.fetchall()]
    conn.close()
    return nos


def main():
    sys.path.insert(0, str(REPO_ROOT))
    from auctionmaster.api_client import fetch_bid_notice_by_no
    from auctionmaster.ingest import normalise_bid_notice_item
    from auctionmaster.db import db_session, upsert_tender

    logger.info("=" * 60)
    logger.info("蹂댁셿 enrichment ?쒖옉  (%s)",
                datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"))
    logger.info("DB: %s", DB_PATH)
    logger.info("=" * 60)

    notice_nos = get_target_notice_nos()
    logger.info("???怨듦퀬踰덊샇: %d嫄?(est_price ?덉쓬, work_type NULL)", len(notice_nos))

    if not notice_nos:
        logger.info("蹂댁셿 ????놁쓬. 醫낅즺.")
        return

    total_saved = 0
    failed_nos  = []

    for i, notice_no in enumerate(notice_nos, 1):
        if i % 50 == 0 or i == 1:
            logger.info("  吏꾪뻾: %d/%d  (??? %d嫄?", i, len(notice_nos), total_saved)

        cnt = 0
        success = False

        for attempt in range(1, 4):
            try:
                items = fetch_bid_notice_by_no(notice_no)
                if items is None:
                    break   # API 諛섑솚 ?놁쓬 ???곗씠???녿뒗 怨듦퀬, ?ㅽ궢

                with db_session(DB_PATH) as conn:
                    for item in items:
                        rec = normalise_bid_notice_item(item)
                        if rec.get("notice_no"):
                            upsert_tender(conn, rec)
                            cnt += 1
                success = True
                break
            except Exception as e:
                logger.warning("[%s] ?쒕룄 %d ?ㅽ뙣: %s", notice_no, attempt, e)
                if attempt < 3:
                    time.sleep(RETRY_SECS)

        if success:
            total_saved += cnt
        else:
            failed_nos.append(notice_no)

        time.sleep(REQUEST_DELAY)

    # ?? 寃곌낵 ?뺤씤 ??????????????????????????????????????????????????????????????
    logger.info("=" * 60)
    logger.info(
        "Supplement enrichment complete: processed=%d saved=%d failed=%d",
        len(notice_nos), total_saved, len(failed_nos),
    )
    if failed_nos:
        logger.warning("  ?ㅽ뙣 怨듦퀬: %s", failed_nos[:10])

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM tenders WHERE base_amount > 0 AND est_price > 0 AND work_type IS NOT NULL AND work_type != ''")
    n_with_wt = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM tenders WHERE base_amount > 0 AND est_price > 0")
    n_total   = c.fetchone()[0]
    conn.close()
    logger.info("  work_type 梨꾩썙吏?嫄? %d / %d", n_with_wt, n_total)

    # ?? ?먮룞 ?ы븰??????????????????????????????????????????????????????????????
    logger.info("Starting retrain...")
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "main.py"), "train",
         "--filter-region", "寃쎄린"],
        capture_output=True, text=True, cwd=str(REPO_ROOT),
    )
    logger.info((result.stdout or "")[-3000:])
    if result.returncode == 0:
        logger.info("???ы븰???꾨즺")
    else:
        logger.error("???ы븰???ㅽ뙣 (rc=%d)\n%s",
                     result.returncode, (result.stderr or "")[-1000:])

    # ?? 異붿쿇 ?뚯뒪??????????????????????????????????????????????????????????????
    logger.info("Running recommend smoke test...")
    result2 = subprocess.run(
        [sys.executable, str(REPO_ROOT / "main.py"), "recommend",
         "--notice-json", str(REPO_ROOT / "sample_notice.json")],
        capture_output=True, text=True, cwd=str(REPO_ROOT),
    )
    logger.info((result2.stdout or "")[-2000:])

    logger.info("=" * 60)
    logger.info("?럦 ?꾩껜 ?꾨즺 (%s)",
                datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"))
    logger.info("    ?숈뒿 紐⑤뜽 : %s", REPO_ROOT / "g2b_model.pkl")
    logger.info("    濡쒓렇      : %s", LOG_FILE)
    logger.info("=" * 60)


if __name__ == "__main__":
    main()


