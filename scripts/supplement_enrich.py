"""Supplement notice fields for rows that already have price data.

This script targets tenders that already have both `base_amount` and
`est_price`, but still lack fields such as `work_type` or `lower_rate`.
It refetches detailed bid-notice rows notice-by-notice, upserts the normalized
records, then runs a retrain and recommendation smoke check.
"""

from __future__ import annotations

import logging
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from auctionmaster.config import DB_PATH


LOG_FILE = REPO_ROOT / "supplement_enrich.log"
KST = timezone(timedelta(hours=9))
REQUEST_DELAY = 0.5
RETRY_SECS = 300
DEFAULT_REGION_FILTER = "\uacbd\uae30"


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(str(LOG_FILE), encoding="utf-8"),
    ],
)
logger = logging.getLogger("supplement_enrich")


def get_target_notice_nos(db_path: str = DB_PATH) -> list[str]:
    """Return notice numbers missing supplemental bid-notice fields."""
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT DISTINCT notice_no
            FROM tenders
            WHERE base_amount > 0
              AND est_price > 0
              AND (work_type IS NULL OR work_type = '')
            ORDER BY notice_no
            """
        ).fetchall()
        return [row[0] for row in rows]
    finally:
        conn.close()


def main() -> None:
    from auctionmaster.api_client import fetch_bid_notice_by_no
    from auctionmaster.db import db_session, upsert_tender
    from auctionmaster.ingest import normalise_bid_notice_item

    logger.info("=" * 60)
    logger.info("Supplement enrichment started (%s)", datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"))
    logger.info("DB: %s", DB_PATH)
    logger.info("=" * 60)

    notice_nos = get_target_notice_nos()
    logger.info("Target notice count: %d (has price data, missing work_type)", len(notice_nos))

    if not notice_nos:
        logger.info("Nothing to supplement. Exiting.")
        return

    total_saved = 0
    failed_nos: list[str] = []

    for index, notice_no in enumerate(notice_nos, start=1):
        if index % 50 == 0 or index == 1:
            logger.info("Progress %d/%d (saved=%d)", index, len(notice_nos), total_saved)

        saved_count = 0
        success = False

        for attempt in range(1, 4):
            try:
                items = fetch_bid_notice_by_no(notice_no)
                if items is None:
                    break

                with db_session(DB_PATH) as conn:
                    for item in items:
                        record = normalise_bid_notice_item(item)
                        if record.get("notice_no"):
                            upsert_tender(conn, record)
                            saved_count += 1

                success = True
                break
            except Exception as exc:
                logger.warning("[%s] attempt %d failed: %s", notice_no, attempt, exc)
                if attempt < 3:
                    time.sleep(RETRY_SECS)

        if success:
            total_saved += saved_count
        else:
            failed_nos.append(notice_no)

        time.sleep(REQUEST_DELAY)

    logger.info("=" * 60)
    logger.info(
        "Supplement enrichment complete: processed=%d saved=%d failed=%d",
        len(notice_nos),
        total_saved,
        len(failed_nos),
    )
    if failed_nos:
        logger.warning("Failed notice sample: %s", failed_nos[:10])

    conn = sqlite3.connect(DB_PATH)
    try:
        with_work_type = conn.execute(
            """
            SELECT COUNT(*)
            FROM tenders
            WHERE base_amount > 0
              AND est_price > 0
              AND work_type IS NOT NULL
              AND work_type != ''
            """
        ).fetchone()[0]
        total_with_price = conn.execute(
            "SELECT COUNT(*) FROM tenders WHERE base_amount > 0 AND est_price > 0"
        ).fetchone()[0]
    finally:
        conn.close()

    logger.info("Coverage after supplement: work_type=%d / %d", with_work_type, total_with_price)

    logger.info("Starting retrain...")
    train_result = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "main.py"),
            "train",
            "--filter-region",
            DEFAULT_REGION_FILTER,
        ],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        check=False,
    )
    logger.info((train_result.stdout or "")[-3000:])
    if train_result.returncode == 0:
        logger.info("Retrain completed successfully.")
    else:
        logger.error(
            "Retrain failed (rc=%d)\n%s",
            train_result.returncode,
            (train_result.stderr or "")[-1000:],
        )

    logger.info("Running recommendation smoke check...")
    recommend_result = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "main.py"),
            "recommend",
            "--notice-json",
            str(REPO_ROOT / "sample_notice.json"),
        ],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        check=False,
    )
    logger.info((recommend_result.stdout or "")[-2000:])

    logger.info("=" * 60)
    logger.info("Supplement pipeline complete (%s)", datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"))
    logger.info("Model path: %s", REPO_ROOT / "g2b_model.pkl")
    logger.info("Log file: %s", LOG_FILE)
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
