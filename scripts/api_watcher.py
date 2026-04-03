"""Wait for the reserve-price API to recover, then launch a full build.

Operational flow:

1. wait until 03:00 KST
2. poll the reserve-price detail endpoint every hour
3. once the API responds with data, run `main.py build`
4. exit after the build succeeds or fails
"""

from __future__ import annotations

import logging
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

KST = timezone(timedelta(hours=9))
START_HOUR_KST = 3
CHECK_INTERVAL = 3600
API_TIMEOUT = 15

HEALTH_BGN_DT = "202301010000"
HEALTH_END_DT = "202301072359"

BUILD_CMD = [
    sys.executable,
    str(REPO_ROOT / "main.py"),
    "build",
    "--start",
    "20230101",
    "--end",
    "20251231",
    "--enrich",
    "--filter-region",
    "\uacbd\uae30",
]
BUILD_LOG = REPO_ROOT / "build_gyeonggi.log"


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(str(REPO_ROOT / "api_watcher.log"), encoding="utf-8"),
    ],
)
logger = logging.getLogger("api_watcher")


def _check_api_alive() -> bool:
    """Return True when the reserve-price detail API responds with data."""
    try:
        from auctionmaster.config import BID_RESULT_BASE_URL, OP_PREPAR_CNSTWK, require_api_key

        url = f"{BID_RESULT_BASE_URL}/{OP_PREPAR_CNSTWK}"
        params = {
            "ServiceKey": require_api_key(),
            "type": "json",
            "inqryDiv": "1",
            "inqryBgnDt": HEALTH_BGN_DT,
            "inqryEndDt": HEALTH_END_DT,
            "numOfRows": "1",
            "pageNo": "1",
        }
        response = requests.get(url, params=params, timeout=API_TIMEOUT)
        response.raise_for_status()

        payload = response.json()
        inner = payload.get("response", payload)
        body = inner.get("body", {}) if isinstance(inner, dict) else {}
        total = int(body.get("totalCount", 0) or 0)
        logger.info("Reserve-price API health totalCount=%d", total)
        return total > 0
    except Exception as exc:
        logger.warning("Reserve-price API health check failed: %s", exc)
        return False


def _wait_until_start_hour() -> None:
    """Sleep until the configured 03:00 KST start time."""
    now = datetime.now(KST)
    target = now.replace(hour=START_HOUR_KST, minute=0, second=0, microsecond=0)
    if now >= target:
        return

    seconds = (target - now).total_seconds()
    logger.info(
        "Current time %s KST; waiting until %02d:00 KST (%.0f min / %.1f h)",
        now.strftime("%H:%M:%S"),
        START_HOUR_KST,
        seconds / 60,
        seconds / 3600,
    )
    time.sleep(seconds)


def _run_build() -> int:
    """Run the build command and mirror output into a log file."""
    logger.info("Running build: %s", " ".join(BUILD_CMD))
    logger.info("Build log: %s", BUILD_LOG)

    with BUILD_LOG.open("w", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            BUILD_CMD,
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
            log_file.write(line)
            log_file.flush()
        process.wait()

    return process.returncode


def main() -> None:
    logger.info("=" * 60)
    logger.info("Reserve-price API watcher started")
    logger.info("Health target: getOpengResultListInfoCnstwkPreparPcDetail")
    logger.info("Schedule: start at %02d:00 KST and poll every hour", START_HOUR_KST)
    logger.info("=" * 60)

    _wait_until_start_hour()

    attempt = 0
    while True:
        attempt += 1
        now_str = datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST")
        logger.info("-" * 60)
        logger.info("[Attempt %d] %s", attempt, now_str)
        logger.info("Checking API health")

        if _check_api_alive():
            logger.info("API is healthy; starting build immediately.")
            return_code = _run_build()
            if return_code == 0:
                logger.info("Build completed successfully. Watcher exiting.")
            else:
                logger.error("Build failed (returncode=%d). Watcher exiting.", return_code)
            break

        next_check = (datetime.now(KST) + timedelta(seconds=CHECK_INTERVAL)).strftime("%H:%M KST")
        logger.info("API is still unavailable. Next check: %s", next_check)
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
