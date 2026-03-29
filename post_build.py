"""
post_build.py
=============
빌드(PID) 완료 대기 → 학습(train) → 추천 테스트(recommend) 자동 실행.

실행:
    nohup python3 post_build.py <BUILD_PID> > /dev/null 2>&1 &
"""

import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ─── 설정 ─────────────────────────────────────────────────────────────────────
KST         = timezone(timedelta(hours=9))
PROJECT_DIR = Path(__file__).parent.resolve()
LOG_FILE    = PROJECT_DIR / "post_build.log"

TRAIN_CMD = [
    sys.executable, str(PROJECT_DIR / "main.py"), "train",
    "--filter-region",    "경기",
    "--filter-work-type", "조경시설물설치공사업",
]

RECOMMEND_CMD = [
    sys.executable, str(PROJECT_DIR / "main.py"), "recommend",
    "--notice-json", str(PROJECT_DIR / "sample_notice.json"),
]

STATS_CMD = [
    sys.executable, str(PROJECT_DIR / "main.py"), "stats",
]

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
logger = logging.getLogger("post_build")


def _now_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST")


def _pid_alive(pid: int) -> bool:
    """PID 가 살아있으면 True."""
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # 권한 없으면 살아있다는 뜻


def wait_for_pid(pid: int, poll_secs: int = 30):
    """PID 가 종료될 때까지 poll_secs 초 간격으로 대기."""
    logger.info("빌드 PID %d 완료 대기 중 …  (매 %d초 폴링)", pid, poll_secs)
    elapsed = 0
    while _pid_alive(pid):
        time.sleep(poll_secs)
        elapsed += poll_secs
        logger.info("  … 빌드 진행 중  (경과: %d분)", elapsed // 60)
    logger.info("✅  PID %d 종료 확인 (%s)", pid, _now_kst())


def run_cmd(cmd: list, label: str) -> int:
    """명령을 실행하고 stdout/stderr 를 로그에 스트리밍."""
    logger.info("=" * 60)
    logger.info("▶ %s 시작: %s", label, " ".join(cmd))
    logger.info("=" * 60)

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        cwd=str(PROJECT_DIR),
    )
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        # 파일 핸들러는 basicConfig 에서 등록됐으므로 logger.info 도 가능하지만
        # 이미 개행 포함이라 strip 해서 INFO 로그에 넣음
        stripped = line.rstrip()
        if stripped:
            logger.info("%s", stripped)
    proc.wait()

    if proc.returncode == 0:
        logger.info("✅  %s 정상 완료 (returncode=0)", label)
    else:
        logger.error("❌  %s 비정상 종료 (returncode=%d)", label, proc.returncode)

    return proc.returncode


def check_db_summary():
    """학습 전 DB 현황을 로그에 남깁니다."""
    try:
        import sqlite3
        db_path = PROJECT_DIR / "g2b_data.db"
        conn = sqlite3.connect(str(db_path))
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM tenders")
        n_tenders = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM reserve_prices")
        n_rp = c.fetchone()[0]
        c.execute("SELECT MIN(open_datetime), MAX(open_datetime) FROM tenders")
        row = c.fetchone()
        conn.close()
        logger.info("─── DB 현황 ─────────────────────────────")
        logger.info("  tenders      : %d 건", n_tenders)
        logger.info("  reserve_prices: %d 건", n_rp)
        logger.info("  날짜범위     : %s ~ %s", row[0], row[1])
        logger.info("─────────────────────────────────────────")
    except Exception as e:
        logger.warning("DB 현황 조회 실패: %s", e)


def main():
    if len(sys.argv) < 2:
        logger.error("사용법: python3 post_build.py <BUILD_PID>")
        sys.exit(1)

    try:
        build_pid = int(sys.argv[1])
    except ValueError:
        logger.error("PID 는 정수여야 합니다: %s", sys.argv[1])
        sys.exit(1)

    logger.info("=" * 60)
    logger.info("Post-Build 자동화 시작  (%s)", _now_kst())
    logger.info("  모니터링 PID : %d", build_pid)
    logger.info("  프로젝트 경로: %s", PROJECT_DIR)
    logger.info("=" * 60)

    # ── STEP 1: 빌드 완료 대기 ──────────────────────────────
    if _pid_alive(build_pid):
        wait_for_pid(build_pid, poll_secs=60)
    else:
        logger.info("PID %d 이미 종료됨 → 즉시 다음 단계 진행", build_pid)

    # 잠시 대기 (DB flush 보장)
    time.sleep(5)
    check_db_summary()

    # ── STEP 2: 학습 ────────────────────────────────────────
    rc_train = run_cmd(TRAIN_CMD, "학습(train)")
    if rc_train != 0:
        logger.error("학습 실패. 프로세스 종료.")
        sys.exit(rc_train)

    # ── STEP 3: 통계 ────────────────────────────────────────
    run_cmd(STATS_CMD, "통계(stats)")

    # ── STEP 4: 추천 테스트 ─────────────────────────────────
    rc_rec = run_cmd(RECOMMEND_CMD, "추천(recommend)")

    # ── 완료 보고 ────────────────────────────────────────────
    logger.info("=" * 60)
    if rc_train == 0 and rc_rec == 0:
        logger.info("🎉  전체 파이프라인 완료!  (%s)", _now_kst())
        logger.info("    학습 모델  : %s", PROJECT_DIR / "g2b_model.pkl")
        logger.info("    로그       : %s", LOG_FILE)
    else:
        logger.error("⚠️   일부 단계 실패. 로그 확인: %s", LOG_FILE)
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
