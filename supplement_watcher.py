"""
supplement_watcher.py
=====================
입찰공고 API 복구 감지 후 supplement_enrich.py 자동 실행.

동작:
  1. 1시간마다 입찰공고 API 헬스체크
  2. 복구 확인 시 supplement_enrich.py 실행 (work_type 보완 + 재학습)
  3. 완료 후 종료

실행:
    nohup python3 supplement_watcher.py > /dev/null 2>&1 &
"""

import logging
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_DIR    = Path(__file__).parent.resolve()
LOG_FILE       = PROJECT_DIR / "supplement_watcher.log"
KST            = timezone(timedelta(hours=9))
CHECK_INTERVAL = 3600    # 1시간
API_TIMEOUT    = 15

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(str(LOG_FILE), encoding="utf-8"),
    ],
)
logger = logging.getLogger("supp_watcher")


def _api_alive() -> bool:
    """입찰공고 API (inqryDiv=1) 헬스체크."""
    sys.path.insert(0, str(PROJECT_DIR))
    try:
        from config import API_KEY, BID_NOTICE_BASE_URL, OP_BID_CNSTWK
        import requests
        url    = f"{BID_NOTICE_BASE_URL}/{OP_BID_CNSTWK}"
        params = {
            "ServiceKey":  API_KEY,
            "type":        "json",
            "inqryDiv":    "1",
            "inqryBgnDt":  "202301010000",
            "inqryEndDt":  "202301072359",
            "numOfRows":   "1",
            "pageNo":      "1",
        }
        resp  = requests.get(url, params=params, timeout=API_TIMEOUT)
        resp.raise_for_status()
        body  = resp.json().get("response", {}).get("body", {})
        total = int(body.get("totalCount", 0) or 0)
        logger.info("헬스체크 totalCount=%d", total)
        return total > 0
    except Exception as e:
        logger.warning("헬스체크 실패: %s", e)
        return False


def main():
    logger.info("=" * 60)
    logger.info("supplement_watcher 시작  (%s)",
                datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"))
    logger.info("입찰공고 API 복구 대기 중 …  (매 %d분마다 확인)", CHECK_INTERVAL // 60)
    logger.info("=" * 60)

    attempt = 0
    while True:
        attempt += 1
        logger.info("── [시도 %d] %s ──",
                    attempt, datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"))

        if _api_alive():
            logger.info("✅ 입찰공고 API 정상!  supplement_enrich 시작 …")
            result = subprocess.run(
                [sys.executable, str(PROJECT_DIR / "supplement_enrich.py")],
                cwd=str(PROJECT_DIR),
            )
            if result.returncode == 0:
                logger.info("✅ supplement_enrich 완료. watcher 종료.")
            else:
                logger.error("❌ supplement_enrich 실패 (rc=%d).", result.returncode)
            break
        else:
            next_t = (datetime.now(KST) + timedelta(seconds=CHECK_INTERVAL)
                     ).strftime("%H:%M KST")
            logger.info("❌ API 아직 복구 안 됨. 다음 시도: %s", next_t)
            time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
