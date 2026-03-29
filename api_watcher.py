"""
api_watcher.py
==============
API 복구 감지 후 자동으로 build 를 시작하는 워처 스크립트.

동작:
  1. 한국시간(KST) 오전 03:00 까지 대기
  2. 이후 1시간 간격으로 예비가격상세 API 상태 확인
  3. 정상 응답 (totalCount > 0) 이 돌아오면 즉시 build 시작
  4. build 완료(또는 실패) 후 워처 종료

실행:
  python3 api_watcher.py          # 포그라운드
  python3 api_watcher.py &        # 백그라운드 (nohup 권장)
"""

import logging
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

# ─── 설정 ─────────────────────────────────────────────────────────────────────
KST             = timezone(timedelta(hours=9))
START_HOUR_KST  = 3          # 오전 03:00 부터 첫 시도
CHECK_INTERVAL  = 3600       # 1시간 간격 (초)
API_TIMEOUT     = 15         # 헬스체크 HTTP 타임아웃 (초)

# 헬스체크: 2023-01-01~07 예비가격상세 1건만 요청
HEALTH_BGN_DT   = "202301010000"
HEALTH_END_DT   = "202301072359"

# 빌드 명령
BUILD_CMD = [
    sys.executable, "main.py", "build",
    "--start",         "20230101",
    "--end",           "20251231",
    "--enrich",
    "--filter-region", "경기",
]
BUILD_LOG = "build_gyeonggi.log"

# ─── 로깅 설정 ────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("api_watcher.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("watcher")


# ─── 헬스체크 ─────────────────────────────────────────────────────────────────

def _check_api_alive() -> bool:
    """
    예비가격상세 API 가 살아있는지 확인합니다.
    inqryDiv=2 (공고번호별) 방식으로 테스트합니다.
    알려진 데이터가 있는 날짜범위(inqryDiv=1)로 totalCount > 0 이면 OK.
    """
    try:
        # config 를 임포트해 API 키/URL 재사용
        from config import API_KEY, BID_RESULT_BASE_URL, OP_PREPAR_CNSTWK

        url    = f"{BID_RESULT_BASE_URL}/{OP_PREPAR_CNSTWK}"
        params = {
            "ServiceKey":  API_KEY,
            "type":        "json",
            "inqryDiv":    "1",        # 날짜범위 조회 – 범용 헬스체크
            "inqryBgnDt":  HEALTH_BGN_DT,
            "inqryEndDt":  HEALTH_END_DT,
            "numOfRows":   "1",
            "pageNo":      "1",
        }
        resp = requests.get(url, params=params, timeout=API_TIMEOUT)
        resp.raise_for_status()
        data  = resp.json()
        inner = data.get("response", data)
        body  = inner.get("body", {}) if isinstance(inner, dict) else {}
        total = int(body.get("totalCount", 0) or 0)
        logger.info("헬스체크 응답: totalCount=%d", total)
        return total > 0

    except Exception as exc:
        logger.warning("헬스체크 실패: %s", exc)
        return False


# ─── 대기 헬퍼 ────────────────────────────────────────────────────────────────

def _wait_until_start_hour():
    """현재 KST 가 START_HOUR_KST 이전이면 그 시각까지 대기합니다."""
    now    = datetime.now(KST)
    target = now.replace(hour=START_HOUR_KST, minute=0, second=0, microsecond=0)
    if now >= target:
        return   # 이미 03:00 이후 → 즉시 시작
    secs = (target - now).total_seconds()
    logger.info(
        "현재 %s KST  →  오전 %02d:00 KST 까지 %.0f분(%.1f시간) 대기 …",
        now.strftime("%H:%M:%S"), START_HOUR_KST, secs / 60, secs / 3600,
    )
    time.sleep(secs)


# ─── 빌드 실행 ────────────────────────────────────────────────────────────────

def _run_build() -> int:
    """빌드를 실행하고 종료 코드를 반환합니다."""
    logger.info("빌드 시작: %s", " ".join(BUILD_CMD))
    logger.info("로그 파일: %s", BUILD_LOG)

    with open(BUILD_LOG, "w", encoding="utf-8") as lf:
        proc = subprocess.Popen(
            BUILD_CMD,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
        )
        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            lf.write(line)
            lf.flush()
        proc.wait()

    return proc.returncode


# ─── 메인 루프 ────────────────────────────────────────────────────────────────

def main():
    logger.info("=" * 60)
    logger.info("API 워처 시작")
    logger.info("확인 대상: getOpengResultListInfoCnstwkPreparPcDetail")
    logger.info("첫 시도:   KST 오전 %02d:00  /  이후 매 1시간", START_HOUR_KST)
    logger.info("=" * 60)

    # 오전 3시까지 대기
    _wait_until_start_hour()

    attempt = 0
    while True:
        attempt += 1
        now_str = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST")
        logger.info("──────────────────────────────────────────────────────")
        logger.info("[시도 %d]  %s", attempt, now_str)
        logger.info("API 상태 확인 중 …")

        if _check_api_alive():
            logger.info("✅  API 정상 확인! 빌드를 즉시 시작합니다.")
            rc = _run_build()
            if rc == 0:
                logger.info("✅  빌드 정상 완료 (returncode=0). 워처 종료.")
            else:
                logger.error("❌  빌드 비정상 종료 (returncode=%d). 워처 종료.", rc)
            break

        else:
            next_kst = (datetime.now(KST) + timedelta(seconds=CHECK_INTERVAL)
                       ).strftime("%H:%M KST")
            logger.info("❌  API 아직 점검 중.  다음 시도: %s  (1시간 후)", next_kst)
            time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
