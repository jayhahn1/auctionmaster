"""Wait for the bid-notice API to recover, then run supplement enrichment."""

from __future__ import annotations

import logging
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

LOG_FILE = REPO_ROOT / "supplement_watcher.log"
KST = timezone(timedelta(hours=9))
CHECK_INTERVAL = 3600
API_TIMEOUT = 15


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(str(LOG_FILE), encoding="utf-8"),
    ],
)
logger = logging.getLogger("supplement_watcher")


def _api_alive() -> bool:
    """Return True when the bid-notice list API responds with data."""
    try:
        import requests

        from auctionmaster.config import BID_NOTICE_BASE_URL, OP_BID_CNSTWK, require_api_key

        url = f"{BID_NOTICE_BASE_URL}/{OP_BID_CNSTWK}"
        params = {
            "ServiceKey": require_api_key(),
            "type": "json",
            "inqryDiv": "1",
            "inqryBgnDt": "202301010000",
            "inqryEndDt": "202301072359",
            "numOfRows": "1",
            "pageNo": "1",
        }
        response = requests.get(url, params=params, timeout=API_TIMEOUT)
        response.raise_for_status()
        body = response.json().get("response", {}).get("body", {})
        total = int(body.get("totalCount", 0) or 0)
        logger.info("Bid-notice API health totalCount=%d", total)
        return total > 0
    except Exception as exc:
        logger.warning("Bid-notice API health check failed: %s", exc)
        return False


def main() -> None:
    logger.info("=" * 60)
    logger.info("supplement_watcher started (%s)", datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"))
    logger.info("Waiting for the bid-notice API to recover (%d minute interval)", CHECK_INTERVAL // 60)
    logger.info("=" * 60)

    attempt = 0
    while True:
        attempt += 1
        logger.info("[Attempt %d] %s", attempt, datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"))

        if _api_alive():
            logger.info("Bid-notice API is back; starting supplement_enrich.py")
            result = subprocess.run(
                [sys.executable, str(REPO_ROOT / "scripts" / "supplement_enrich.py")],
                cwd=str(REPO_ROOT),
                check=False,
            )
            if result.returncode == 0:
                logger.info("supplement_enrich completed successfully. Watcher exiting.")
            else:
                logger.error("supplement_enrich failed (rc=%d). Watcher exiting.", result.returncode)
            break

        next_check = (datetime.now(KST) + timedelta(seconds=CHECK_INTERVAL)).strftime("%H:%M KST")
        logger.info("API is still unavailable. Next check: %s", next_check)
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
