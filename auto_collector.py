"""
auto_collector.py
=================
나라장터 공사 입찰 데이터 자동 누적 수집기.

기능:
  - DB의 마지막 수집 날짜를 확인하여 누락된 기간을 자동으로 채움
  - 새 데이터 수집 완료 후 모델 재학습
  - 데몬 모드(--loop) 또는 1회 실행 모드(기본) 지원
  - macOS LaunchAgent / cron 에서 1회 실행 모드로 호출하는 방식을 권장

실행 예시:
  # 1회 실행 (LaunchAgent/cron 권장)
  python3 auto_collector.py

  # 특정 날짜 범위 강제 수집
  python3 auto_collector.py --start 20260101 --end 20260303

  # 데몬 모드 (24시간마다 반복)
  python3 auto_collector.py --loop --interval 86400

상태 파일: auto_collector_state.json
  {"last_end": "2025-12-31"}  ← 마지막 수집 종료일 기록

로그 파일: auto_collector.log
"""

import argparse
import json
import logging
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

# ─── 설정 ─────────────────────────────────────────────────────────────────────
PROJECT_DIR    = Path(__file__).parent.resolve()
STATE_FILE     = PROJECT_DIR / "auto_collector_state.json"
LOG_FILE       = PROJECT_DIR / "auto_collector.log"

KST            = timezone(timedelta(hours=9))

# 수집이 없었을 경우 이 날짜부터 시작
DEFAULT_START  = date(2026, 1, 1)

# 수집 종료일: 어제 (오늘 데이터는 아직 완결되지 않을 수 있음)
def _yesterday() -> date:
    return datetime.now(KST).date() - timedelta(days=1)

# 기본 필터 지역
FILTER_REGION  = "경기"

# 재학습 여부 (새 데이터가 있을 때만 실행)
TRAIN_AFTER_BUILD = True

# ─── 로깅 설정 ────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(str(LOG_FILE), encoding="utf-8"),
    ],
)
logger = logging.getLogger("auto_collector")


# ─── 상태 관리 ────────────────────────────────────────────────────────────────

def _load_state() -> dict:
    """상태 파일을 읽습니다. 없으면 빈 dict 반환."""
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception as e:
            logger.warning("상태 파일 읽기 실패 (%s), 초기화합니다.", e)
    return {}


def _save_state(state: dict) -> None:
    """상태 파일에 씁니다."""
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _get_last_end_date(state: dict) -> date:
    """
    마지막 수집 종료일을 반환합니다.
    상태 파일에 없으면 DEFAULT_START - 1일 반환 (내일 수집 시작 = DEFAULT_START).
    """
    raw = state.get("last_end")
    if raw:
        try:
            return date.fromisoformat(raw)
        except ValueError:
            pass
    return DEFAULT_START - timedelta(days=1)


# ─── 빌드/학습 실행 ───────────────────────────────────────────────────────────

def _run_build(start: date, end: date) -> int:
    """
    main.py build 를 실행합니다.
    반환값: 종료 코드 (0 = 성공)
    """
    cmd = [
        sys.executable, str(PROJECT_DIR / "main.py"), "build",
        "--start", start.strftime("%Y%m%d"),
        "--end",   end.strftime("%Y%m%d"),
        "--enrich",
        "--filter-region", FILTER_REGION,
    ]
    logger.info("▶ build 실행: %s → %s", start, end)
    logger.info("  명령: %s", " ".join(cmd))

    # 빌드 로그는 auto_collector.log 와 별도 파일에 동시 기록
    build_log_path = PROJECT_DIR / f"build_{start.strftime('%Y%m%d')}_{end.strftime('%Y%m%d')}.log"
    try:
        with open(build_log_path, "w", encoding="utf-8") as lf:
            proc = subprocess.Popen(
                cmd,
                cwd=str(PROJECT_DIR),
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
    except Exception as exc:
        logger.error("build 실행 중 오류: %s", exc)
        return 1


def _run_train() -> int:
    """
    main.py train 을 실행합니다.
    반환값: 종료 코드 (0 = 성공)
    """
    cmd = [
        sys.executable, str(PROJECT_DIR / "main.py"), "train",
        "--filter-region", FILTER_REGION,
    ]
    logger.info("▶ train 실행")
    logger.info("  명령: %s", " ".join(cmd))
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(PROJECT_DIR),
            stdout=sys.stdout,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
        )
        return proc.returncode
    except Exception as exc:
        logger.error("train 실행 중 오류: %s", exc)
        return 1


# ─── 단일 수집 사이클 ──────────────────────────────────────────────────────────

def collect_once(force_start: date | None = None, force_end: date | None = None) -> bool:
    """
    누락된 데이터를 1회 수집하고 모델을 재학습합니다.

    Parameters
    ----------
    force_start : 강제 시작일 (None이면 상태 파일 기반 자동 결정)
    force_end   : 강제 종료일 (None이면 어제)

    Returns
    -------
    bool : 새 데이터가 수집되었으면 True
    """
    state    = _load_state()
    end_date = force_end if force_end else _yesterday()

    if force_start:
        start_date = force_start
    else:
        last_end   = _get_last_end_date(state)
        start_date = last_end + timedelta(days=1)

    now_kst = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST")
    logger.info("=" * 60)
    logger.info("자동 수집 시작  (%s)", now_kst)
    logger.info("수집 범위: %s → %s", start_date, end_date)
    logger.info("=" * 60)

    if start_date > end_date:
        logger.info("수집할 새 데이터 없음 (start=%s > end=%s).", start_date, end_date)
        return False

    # ── 빌드 실행 ─────────────────────────────────────────────────────────────
    rc = _run_build(start_date, end_date)
    if rc != 0:
        logger.error("❌ build 실패 (rc=%d).  상태 파일 갱신 안 함.", rc)
        return False

    logger.info("✅ build 성공.")

    # ── 상태 저장 (종료일 기록) ────────────────────────────────────────────────
    state["last_end"]       = end_date.isoformat()
    state["last_run"]       = datetime.now(KST).isoformat()
    state["last_start"]     = start_date.isoformat()
    _save_state(state)
    logger.info("상태 저장: last_end=%s", end_date)

    # ── 모델 재학습 ───────────────────────────────────────────────────────────
    if TRAIN_AFTER_BUILD:
        rc_train = _run_train()
        if rc_train == 0:
            logger.info("✅ 모델 재학습 완료.")
        else:
            logger.warning("⚠️ 모델 재학습 실패 (rc=%d).  이전 모델 유지.", rc_train)

    logger.info("수집 사이클 완료.")
    return True


# ─── 루프 모드 ────────────────────────────────────────────────────────────────

def collect_loop(interval_seconds: int) -> None:
    """
    interval_seconds 간격으로 collect_once 를 반복합니다.
    Ctrl+C 로 종료합니다.
    """
    logger.info("루프 모드 시작  (interval=%d초 = %.1f시간)", interval_seconds, interval_seconds / 3600)
    while True:
        try:
            collect_once()
        except Exception as exc:
            logger.error("수집 중 예외 발생: %s", exc, exc_info=True)

        next_run = datetime.now(KST) + timedelta(seconds=interval_seconds)
        logger.info("다음 수집: %s KST  (%d초 후)", next_run.strftime("%Y-%m-%d %H:%M:%S"), interval_seconds)
        time.sleep(interval_seconds)


# ─── 진입점 ───────────────────────────────────────────────────────────────────

def _parse_date_arg(s: str) -> date:
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise argparse.ArgumentTypeError(f"날짜 형식 오류: '{s}' (YYYYMMDD 또는 YYYY-MM-DD 사용)")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="auto_collector",
        description="나라장터 G2B 데이터 자동 누적 수집기",
    )
    parser.add_argument(
        "--start", type=_parse_date_arg, default=None, metavar="YYYYMMDD",
        help="강제 시작일 (미지정 시 상태 파일 기반 자동 결정)",
    )
    parser.add_argument(
        "--end", type=_parse_date_arg, default=None, metavar="YYYYMMDD",
        help="강제 종료일 (미지정 시 어제)",
    )
    parser.add_argument(
        "--loop", action="store_true",
        help="데몬 모드: interval 간격으로 반복 수집",
    )
    parser.add_argument(
        "--interval", type=int, default=86400, metavar="SECONDS",
        help="루프 모드 반복 간격 (기본: 86400 = 24시간)",
    )
    args = parser.parse_args()

    if args.loop:
        collect_loop(args.interval)
    else:
        collect_once(force_start=args.start, force_end=args.end)


if __name__ == "__main__":
    main()
