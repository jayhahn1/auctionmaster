"""
supplement_enrich.py
====================
est_price 보유 레코드의 work_type / lower_rate / base_amount 보완 수집.

방법: DB에서 est_price는 있지만 work_type이 NULL인 공고번호를 조회한 뒤,
     입찰공고 API(inqryDiv=2: 공고번호별)로 개별 조회 → UPSERT.
     → 날짜범위 mismatch 문제 없이 정확하게 매칭.

실행:
    python3 supplement_enrich.py          # 포그라운드
    nohup python3 supplement_enrich.py > /dev/null 2>&1 &   # 백그라운드
"""

import logging
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ─── 설정 ─────────────────────────────────────────────────────────────────────
PROJECT_DIR  = Path(__file__).parent.resolve()
DB_PATH      = str(PROJECT_DIR / "g2b_data.db")
LOG_FILE     = PROJECT_DIR / "supplement_enrich.log"
KST          = timezone(timedelta(hours=9))
REQUEST_DELAY = 0.5   # 공고번호당 요청 간격 (초)
RETRY_SECS   = 300    # API 실패 chunk 재시도 대기 (초)

# ─── 로깅 ─────────────────────────────────────────────────────────────────────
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
    """est_price 있고 work_type 이 NULL인 공고번호 목록 반환."""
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
    sys.path.insert(0, str(PROJECT_DIR))
    from api_client import fetch_bid_notice_by_no
    from ingest import normalise_bid_notice_item
    from db import db_session, upsert_tender

    logger.info("=" * 60)
    logger.info("보완 enrichment 시작  (%s)",
                datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"))
    logger.info("DB: %s", DB_PATH)
    logger.info("=" * 60)

    notice_nos = get_target_notice_nos()
    logger.info("대상 공고번호: %d건 (est_price 있음, work_type NULL)", len(notice_nos))

    if not notice_nos:
        logger.info("보완 대상 없음. 종료.")
        return

    total_saved = 0
    failed_nos  = []

    for i, notice_no in enumerate(notice_nos, 1):
        if i % 50 == 0 or i == 1:
            logger.info("  진행: %d/%d  (저장: %d건)", i, len(notice_nos), total_saved)

        cnt = 0
        success = False

        for attempt in range(1, 4):
            try:
                items = fetch_bid_notice_by_no(notice_no)
                if items is None:
                    break   # API 반환 없음 → 데이터 없는 공고, 스킵

                with db_session(DB_PATH) as conn:
                    for item in items:
                        rec = normalise_bid_notice_item(item)
                        if rec.get("notice_no"):
                            upsert_tender(conn, rec)
                            cnt += 1
                success = True
                break
            except Exception as e:
                logger.warning("[%s] 시도 %d 실패: %s", notice_no, attempt, e)
                if attempt < 3:
                    time.sleep(RETRY_SECS)

        if success:
            total_saved += cnt
        else:
            failed_nos.append(notice_no)

        time.sleep(REQUEST_DELAY)

    # ── 결과 확인 ──────────────────────────────────────────────────────────────
    logger.info("=" * 60)
    logger.info("보완 완료: 처리=%d건  저장=%d건  실패=%d건",
                len(notice_nos), total_saved, len(failed_nos))
    if failed_nos:
        logger.warning("  실패 공고: %s", failed_nos[:10])

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM tenders WHERE base_amount > 0 AND est_price > 0 AND work_type IS NOT NULL AND work_type != ''")
    n_with_wt = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM tenders WHERE base_amount > 0 AND est_price > 0")
    n_total   = c.fetchone()[0]
    conn.close()
    logger.info("  work_type 채워진 건: %d / %d", n_with_wt, n_total)

    # ── 자동 재학습 ────────────────────────────────────────────────────────────
    logger.info("▶ 재학습 시작 …")
    result = subprocess.run(
        [sys.executable, str(PROJECT_DIR / "main.py"), "train",
         "--filter-region", "경기"],
        capture_output=True, text=True, cwd=str(PROJECT_DIR),
    )
    logger.info((result.stdout or "")[-3000:])
    if result.returncode == 0:
        logger.info("✅ 재학습 완료")
    else:
        logger.error("❌ 재학습 실패 (rc=%d)\n%s",
                     result.returncode, (result.stderr or "")[-1000:])

    # ── 추천 테스트 ────────────────────────────────────────────────────────────
    logger.info("▶ 추천 테스트 …")
    result2 = subprocess.run(
        [sys.executable, str(PROJECT_DIR / "main.py"), "recommend",
         "--notice-json", str(PROJECT_DIR / "sample_notice.json")],
        capture_output=True, text=True, cwd=str(PROJECT_DIR),
    )
    logger.info((result2.stdout or "")[-2000:])

    logger.info("=" * 60)
    logger.info("🎉 전체 완료 (%s)",
                datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"))
    logger.info("    학습 모델 : %s", PROJECT_DIR / "g2b_model.pkl")
    logger.info("    로그      : %s", LOG_FILE)
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
