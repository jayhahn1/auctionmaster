"""Run train, stats, and recommend after a build PID finishes."""

from __future__ import annotations

import logging
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path


KST = timezone(timedelta(hours=9))
REPO_ROOT = Path(__file__).resolve().parents[1]
LOG_FILE = REPO_ROOT / "post_build.log"
DEFAULT_REGION_FILTER = "\uacbd\uae30"

TRAIN_CMD = [
    sys.executable,
    str(REPO_ROOT / "main.py"),
    "train",
    "--filter-region",
    DEFAULT_REGION_FILTER,
]

RECOMMEND_CMD = [
    sys.executable,
    str(REPO_ROOT / "main.py"),
    "recommend",
    "--notice-json",
    str(REPO_ROOT / "sample_notice.json"),
]

STATS_CMD = [
    sys.executable,
    str(REPO_ROOT / "main.py"),
    "stats",
]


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
    """Return True when the process still exists."""
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def wait_for_pid(pid: int, poll_secs: int = 30) -> None:
    """Wait for a process id to finish."""
    logger.info("Waiting for build PID %d (poll=%d sec)", pid, poll_secs)
    elapsed = 0
    while _pid_alive(pid):
        time.sleep(poll_secs)
        elapsed += poll_secs
        logger.info("  Build still running (%d min elapsed)", elapsed // 60)
    logger.info("PID %d finished (%s)", pid, _now_kst())


def run_cmd(command: list[str], label: str) -> int:
    """Run one command and stream stdout/stderr into the log."""
    logger.info("=" * 60)
    logger.info("Starting %s: %s", label, " ".join(command))
    logger.info("=" * 60)

    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        cwd=str(REPO_ROOT),
    )
    assert process.stdout is not None

    for line in process.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        stripped = line.rstrip()
        if stripped:
            logger.info("%s", stripped)

    process.wait()

    if process.returncode == 0:
        logger.info("%s completed successfully (returncode=0)", label)
    else:
        logger.error("%s failed (returncode=%d)", label, process.returncode)

    return process.returncode


def check_db_summary() -> None:
    """Log a short summary of the local SQLite database."""
    try:
        db_path = REPO_ROOT / "g2b_data.db"
        conn = sqlite3.connect(str(db_path))
        try:
            tender_count = conn.execute("SELECT COUNT(*) FROM tenders").fetchone()[0]
            reserve_count = conn.execute("SELECT COUNT(*) FROM reserve_prices").fetchone()[0]
            open_range = conn.execute(
                "SELECT MIN(open_datetime), MAX(open_datetime) FROM tenders"
            ).fetchone()
        finally:
            conn.close()

        logger.info("-" * 60)
        logger.info("DB summary")
        logger.info("  tenders       : %d", tender_count)
        logger.info("  reserve_prices: %d", reserve_count)
        logger.info("  open range    : %s ~ %s", open_range[0], open_range[1])
        logger.info("-" * 60)
    except Exception as exc:
        logger.warning("Could not read DB summary: %s", exc)


def main() -> None:
    if len(sys.argv) < 2:
        logger.error("Usage: python post_build.py <BUILD_PID>")
        sys.exit(1)

    try:
        build_pid = int(sys.argv[1])
    except ValueError:
        logger.error("PID must be an integer: %s", sys.argv[1])
        sys.exit(1)

    logger.info("=" * 60)
    logger.info("Post-build workflow started (%s)", _now_kst())
    logger.info("Build PID: %d", build_pid)
    logger.info("Repo root: %s", REPO_ROOT)
    logger.info("=" * 60)

    if _pid_alive(build_pid):
        wait_for_pid(build_pid, poll_secs=60)
    else:
        logger.info("PID %d is already finished; continuing immediately.", build_pid)

    time.sleep(5)
    check_db_summary()

    train_rc = run_cmd(TRAIN_CMD, "train")
    if train_rc != 0:
        logger.error("Train failed. Stopping the post-build workflow.")
        sys.exit(train_rc)

    run_cmd(STATS_CMD, "stats")
    recommend_rc = run_cmd(RECOMMEND_CMD, "recommend")

    logger.info("=" * 60)
    if train_rc == 0 and recommend_rc == 0:
        logger.info("Post-build workflow completed successfully (%s)", _now_kst())
        logger.info("Model path: %s", REPO_ROOT / "g2b_model.pkl")
        logger.info("Log file: %s", LOG_FILE)
    else:
        logger.error("Some post-build steps failed. Review the log: %s", LOG_FILE)
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
