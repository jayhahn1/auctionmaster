"""
base_amount_watcher.py
======================
입찰공고 API 복구를 기다렸다가 enrich_base_amount.py를 자동 실행합니다.
완료 후 모델 자동 재학습까지 진행합니다.

실행:
    nohup python3 base_amount_watcher.py &
"""

import sys, time, subprocess, logging
from pathlib import Path
from datetime import datetime

PROJECT_DIR = Path(__file__).parent.resolve()
sys.path.insert(0, str(PROJECT_DIR))

LOG_FILE = str(PROJECT_DIR / "base_amount_watcher.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_FILE),
    ],
)
logger = logging.getLogger(__name__)

CHECK_INTERVAL = 1800   # API 상태 확인 주기(초): 30분
TEST_NOTICE_NO = "20230125097"  # 존재하는 공고번호로 API 테스트


def is_api_alive() -> bool:
    """입찰공고 API가 정상 응답하는지 확인."""
    try:
        from api_client import fetch_bid_notice_by_no
        items = fetch_bid_notice_by_no(TEST_NOTICE_NO, max_retries=1)
        return bool(items)
    except Exception as e:
        logger.debug("API 체크 오류: %s", e)
        return False


def main():
    logger.info("=" * 60)
    logger.info("base_amount_watcher 시작")
    logger.info("대상: est_price ✅ & base_amount ❌ 레코드 약 12,900건")
    logger.info("API 복구 확인 주기: %d분마다", CHECK_INTERVAL // 60)
    logger.info("=" * 60)

    while True:
        logger.info("API 상태 확인 중...")
        if is_api_alive():
            logger.info("✅ API 정상 응답! enrich_base_amount.py 시작...")
            break
        else:
            next_check = datetime.now().strftime("%H:%M")
            logger.info("❌ API 아직 막힘 – %d분 후 재확인 (현재 %s)",
                        CHECK_INTERVAL // 60, next_check)
            time.sleep(CHECK_INTERVAL)

    # API 복구됨 → enrich_base_amount 실행
    logger.info("enrich_base_amount.py 실행 시작...")
    try:
        from enrich_base_amount import run
        result = run()
        logger.info("=" * 60)
        logger.info("전체 완료!")
        logger.info("  기초금액 수집: %d건 성공 / %d건 빈응답 / %d건 실패",
                    result["success"], result["empty"], result["fail"])
        logger.info("  재학습도 자동 완료됨")
        logger.info("=" * 60)
    except Exception as e:
        logger.exception("enrich_base_amount 오류: %s", e)


if __name__ == "__main__":
    main()
