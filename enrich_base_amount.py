"""
enrich_base_amount.py
=====================
base_amount(기초금액)이 없는 레코드를 대상으로
입찰공고 API(getBidPblancListInfoCnstwk)를 공고번호별로 재호출하여
bssamt(기초금액), work_type(주공종명), lower_rate(낙찰하한율) 등을 보완합니다.

수집 완료 후 자동으로 경기 지역 전체 재학습을 실행합니다.

실행 방법:
    python3 enrich_base_amount.py
    (nohup으로 백그라운드 실행 권장)
"""

import sqlite3
import logging
import sys
import time
from pathlib import Path

PROJECT_DIR = Path(__file__).parent.resolve()
sys.path.insert(0, str(PROJECT_DIR))

from config import DB_PATH, MODEL_PATH
from db import get_connection, upsert_tender
from api_client import fetch_bid_notice_by_no
from ingest import normalise_bid_notice_item

LOG_FILE = str(PROJECT_DIR / "enrich_base_amount.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_FILE),
    ],
)
logger = logging.getLogger(__name__)

# ── 설정 ────────────────────────────────────────────────────────────────────
SLEEP_OK      = 0.25   # 정상 요청 후 대기(초)
SLEEP_EMPTY   = 0.5    # 빈 응답 후 대기(초)
SLEEP_429     = 90     # 429 Too Many Requests 대기(초)
SLEEP_ERROR   = 5      # 기타 오류 후 대기(초)
BATCH_COMMIT  = 200    # N건마다 커밋
LOG_INTERVAL  = 500    # N건마다 진행 상황 로그
RETRY_429_MAX = 5      # 429 연속 발생 시 최대 재시도


def run(db_path: str = DB_PATH, retrain: bool = True) -> dict:
    conn = get_connection(db_path)

    # ── 대상: est_price는 있지만 base_amount가 없는 레코드 ─────────────────
    rows = conn.execute("""
        SELECT notice_no, notice_ord, open_datetime
        FROM tenders
        WHERE (base_amount IS NULL OR base_amount = 0)
          AND  est_price IS NOT NULL AND est_price > 0
        ORDER BY open_datetime ASC
    """).fetchall()

    total = len(rows)
    logger.info("기초금액 수집 대상: %d건", total)
    logger.info("예상 소요시간: 약 %.0f분 (건당 %.2f초 기준)",
                total * SLEEP_OK / 60, SLEEP_OK)

    success    = 0
    empty      = 0
    fail       = 0
    cnt_429    = 0

    for i, row in enumerate(rows, 1):
        notice_no = row[0]

        if i % LOG_INTERVAL == 0 or i == 1:
            pct = i / total * 100
            logger.info("[%d/%d  %.1f%%] 성공:%d 빈응답:%d 실패:%d",
                        i, total, pct, success, empty, fail)

        try:
            items = fetch_bid_notice_by_no(notice_no, max_retries=1)
            cnt_429 = 0  # 성공했으면 429 카운터 리셋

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
                logger.info("커밋: %d건 처리됨", i)

            time.sleep(SLEEP_OK)

        except Exception as e:
            err_str = str(e)

            if "429" in err_str or "Too Many" in err_str or "rate" in err_str.lower():
                cnt_429 += 1
                wait = SLEEP_429 * min(cnt_429, RETRY_429_MAX)
                logger.warning("429 레이트 리밋 (#%d) – %d초 대기 후 재시도...",
                               cnt_429, wait)
                conn.commit()
                time.sleep(wait)
                # 현재 공고 재시도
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
                logger.debug("오류 [%s]: %s", notice_no, e)
                fail += 1
                time.sleep(SLEEP_ERROR)

    conn.commit()
    conn.close()

    logger.info("=" * 60)
    logger.info("기초금액 수집 완료")
    logger.info("  성공:  %d건", success)
    logger.info("  빈응답: %d건", empty)
    logger.info("  실패:  %d건", fail)
    logger.info("  전체:  %d건", total)
    logger.info("=" * 60)

    # ── 자동 재학습 ────────────────────────────────────────────────────────
    if retrain and success > 0:
        logger.info("자동 재학습 시작 (경기 지역 전체)...")
        from train import run_train
        bundle = run_train(
            db_path=db_path,
            model_path=MODEL_PATH,
            filter_regions=["경기"],
            filter_work_types=[],
        )
        if bundle:
            s = bundle["train_stats"]
            logger.info("재학습 완료: Train=%d  Test=%d  MAE=%.5f  RMSE=%.5f  유효율=%.1f%%",
                        s["n_train"], s["n_test"],
                        s.get("test_mae", 0), s.get("test_rmse", 0),
                        s.get("sim_valid_rate", 0) * 100)
        else:
            logger.warning("재학습 실패 (데이터 부족 가능)")

    return {"success": success, "empty": empty, "fail": fail, "total": total}


if __name__ == "__main__":
    run()
