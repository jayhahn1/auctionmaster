"""Wait for the bid-notice API to recover, then enrich missing base amounts."""

from __future__ import annotations

import logging
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

LOG_FILE = REPO_ROOT / "base_amount_watcher.log"
CHECK_INTERVAL = 1800
TEST_NOTICE_NO = "20230125097"


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(str(LOG_FILE), encoding="utf-8"),
    ],
)
logger = logging.getLogger("base_amount_watcher")


def is_api_alive() -> bool:
    """Return True when the bid-notice detail endpoint returns a sample notice."""
    try:
        from auctionmaster.api_client import fetch_bid_notice_by_no

        items = fetch_bid_notice_by_no(TEST_NOTICE_NO, max_retries=1)
        return bool(items)
    except Exception as exc:
        logger.debug("API check failed: %s", exc)
        return False


def main() -> None:
    logger.info("=" * 60)
    logger.info("Base amount watcher started")
    logger.info("Target backlog: tenders with est_price but missing base_amount")
    logger.info("API health interval: %d minutes", CHECK_INTERVAL // 60)
    logger.info("=" * 60)

    while True:
        logger.info("Checking bid-notice API health")
        if is_api_alive():
            logger.info("API is healthy; starting enrich_base_amount.py")
            break

        next_check = datetime.now().strftime("%H:%M")
        logger.info(
            "API is still unavailable. Retrying in %d minutes (current %s).",
            CHECK_INTERVAL // 60,
            next_check,
        )
        time.sleep(CHECK_INTERVAL)

    try:
        from scripts.enrich_base_amount import run

        result = run()
        logger.info("=" * 60)
        logger.info("Base amount enrichment flow complete")
        logger.info("  success: %d", result["success"])
        logger.info("  empty:   %d", result["empty"])
        logger.info("  fail:    %d", result["fail"])
        logger.info("  retrain also attempted when enrichment succeeded")
        logger.info("=" * 60)
    except Exception as exc:
        logger.exception("enrich_base_amount failed: %s", exc)


if __name__ == "__main__":
    main()
