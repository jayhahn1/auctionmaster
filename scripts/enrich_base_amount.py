"""
enrich_base_amount.py
=====================
base_amount(湲곗큹湲덉븸)???녿뒗 ?덉퐫?쒕? ??곸쑝濡?
?낆같怨듦퀬 API(getBidPblancListInfoCnstwk)瑜?怨듦퀬踰덊샇蹂꾨줈 ?ы샇異쒗븯??
bssamt(湲곗큹湲덉븸), work_type(二쇨났醫낅챸), lower_rate(?숈같?섑븳?? ?깆쓣 蹂댁셿?⑸땲??

?섏쭛 ?꾨즺 ???먮룞?쇰줈 寃쎄린 吏???꾩껜 ?ы븰?듭쓣 ?ㅽ뻾?⑸땲??

?ㅽ뻾 諛⑸쾿:
    python3 enrich_base_amount.py
    (nohup?쇰줈 諛깃렇?쇱슫???ㅽ뻾 沅뚯옣)
"""

import sqlite3
import logging
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from auctionmaster.config import DB_PATH, MODEL_PATH
from auctionmaster.db import get_connection, upsert_tender
from auctionmaster.api_client import fetch_bid_notice_by_no
from auctionmaster.ingest import normalise_bid_notice_item

LOG_FILE = str(REPO_ROOT / "enrich_base_amount.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_FILE),
    ],
)
logger = logging.getLogger(__name__)

# ?? ?ㅼ젙 ????????????????????????????????????????????????????????????????????
SLEEP_OK      = 0.25   # ?뺤긽 ?붿껌 ???湲?珥?
SLEEP_EMPTY   = 0.5    # 鍮??묐떟 ???湲?珥?
SLEEP_429     = 90     # 429 Too Many Requests ?湲?珥?
SLEEP_ERROR   = 5      # 湲고? ?ㅻ쪟 ???湲?珥?
BATCH_COMMIT  = 200    # N嫄대쭏??而ㅻ컠
LOG_INTERVAL  = 500    # N嫄대쭏??吏꾪뻾 ?곹솴 濡쒓렇
RETRY_429_MAX = 5      # 429 ?곗냽 諛쒖깮 ??理쒕? ?ъ떆??


def run(db_path: str = DB_PATH, retrain: bool = True) -> dict:
    conn = get_connection(db_path)

    # ?? ??? est_price???덉?留?base_amount媛 ?녿뒗 ?덉퐫???????????????????
    rows = conn.execute("""
        SELECT notice_no, notice_ord, open_datetime
        FROM tenders
        WHERE (base_amount IS NULL OR base_amount = 0)
          AND  est_price IS NOT NULL AND est_price > 0
        ORDER BY open_datetime ASC
    """).fetchall()

    total = len(rows)
    logger.info("Base amount enrichment target: %d records", total)
    logger.info("?덉긽 ?뚯슂?쒓컙: ??%.0f遺?(嫄대떦 %.2f珥?湲곗?)",
                total * SLEEP_OK / 60, SLEEP_OK)

    success    = 0
    empty      = 0
    fail       = 0
    cnt_429    = 0

    for i, row in enumerate(rows, 1):
        notice_no = row[0]

        if i % LOG_INTERVAL == 0 or i == 1:
            pct = i / total * 100
            logger.info("[%d/%d  %.1f%%] ?깃났:%d 鍮덉쓳??%d ?ㅽ뙣:%d",
                        i, total, pct, success, empty, fail)

        try:
            items = fetch_bid_notice_by_no(notice_no, max_retries=1)
            cnt_429 = 0  # ?깃났?덉쑝硫?429 移댁슫??由ъ뀑

            if not items:
                empty += 1
                time.sleep(SLEEP_EMPTY)
                continue

            saved = False
            for item in items:
                rec = normalise_bid_notice_item(item)
                if rec.get("base_amount") and rec["base_amount"] > 0:
                    upsert_tender(conn, rec)
                    success += 1
                    saved = True
                    break

            if not saved:
                empty += 1

            if i % BATCH_COMMIT == 0:
                conn.commit()
                logger.info("Commit checkpoint after %d rows", i)

            time.sleep(SLEEP_OK)

        except Exception as e:
            err_str = str(e)

            if "429" in err_str or "Too Many" in err_str or "rate" in err_str.lower():
                cnt_429 += 1
                wait = SLEEP_429 * min(cnt_429, RETRY_429_MAX)
                logger.warning("429 ?덉씠??由щ컠 (#%d) ??%d珥??湲????ъ떆??..",
                               cnt_429, wait)
                conn.commit()
                time.sleep(wait)
                # ?꾩옱 怨듦퀬 ?ъ떆??
                try:
                    items2 = fetch_bid_notice_by_no(notice_no, max_retries=1)
                    if items2:
                        for item in items2:
                            rec = normalise_bid_notice_item(item)
                            if rec.get("base_amount") and rec["base_amount"] > 0:
                                upsert_tender(conn, rec)
                                success += 1
                                break
                        else:
                            empty += 1
                    else:
                        empty += 1
                except Exception:
                    fail += 1
            else:
                logger.debug("?ㅻ쪟 [%s]: %s", notice_no, e)
                fail += 1
                time.sleep(SLEEP_ERROR)

    conn.commit()
    conn.close()

    logger.info("=" * 60)
    logger.info("Base amount enrichment complete")
    logger.info("  success: %d", success)
    logger.info("  empty:   %d", empty)
    logger.info("  fail:    %d", fail)
    logger.info("  total:   %d", total)
    logger.info("=" * 60)

    # ?? ?먮룞 ?ы븰??????????????????????????????????????????????????????????
    if retrain and success > 0:
        logger.info("?먮룞 ?ы븰???쒖옉 (寃쎄린 吏???꾩껜)...")
        from auctionmaster.train import run_train
        bundle = run_train(
            db_path=db_path,
            model_path=MODEL_PATH,
            filter_regions=["寃쎄린"],
            filter_work_types=[],
        )
        if bundle:
            s = bundle["train_stats"]
            logger.info("?ы븰???꾨즺: Train=%d  Test=%d  MAE=%.5f  RMSE=%.5f  ?좏슚??%.1f%%",
                        s["n_train"], s["n_test"],
                        s.get("test_mae", 0), s.get("test_rmse", 0),
                        s.get("sim_valid_rate", 0) * 100)
        else:
            logger.warning("?ы븰???ㅽ뙣 (?곗씠??遺議?媛??")

    return {"success": success, "empty": empty, "fail": fail, "total": total}


if __name__ == "__main__":
    run()


