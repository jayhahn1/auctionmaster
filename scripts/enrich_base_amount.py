"""Backfill missing `base_amount` values by fetching bid-notice detail rows.

Target rows are tenders that already have `est_price` but are still missing
`base_amount`. After successful enrichment, the script can optionally retrain
the model for the default Gyeonggi slice.
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from auctionmaster.api_client import fetch_bid_notice_by_no
from auctionmaster.config import DB_PATH, MODEL_PATH
from auctionmaster.db import get_connection, upsert_tender
from auctionmaster.ingest import normalise_bid_notice_item


LOG_FILE = REPO_ROOT / "enrich_base_amount.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(str(LOG_FILE), encoding="utf-8"),
    ],
)
logger = logging.getLogger("enrich_base_amount")

SLEEP_OK = 0.25
SLEEP_EMPTY = 0.5
SLEEP_429 = 90
SLEEP_ERROR = 5
BATCH_COMMIT = 200
LOG_INTERVAL = 500
RETRY_429_MAX = 5
DEFAULT_REGION_FILTER = "\uacbd\uae30"


def run(db_path: str = DB_PATH, retrain: bool = True) -> dict:
    """Fetch and persist missing base amounts."""
    conn = get_connection(db_path)

    rows = conn.execute(
        """
        SELECT notice_no, notice_ord, open_datetime
        FROM tenders
        WHERE (base_amount IS NULL OR base_amount = 0)
          AND est_price IS NOT NULL
          AND est_price > 0
        ORDER BY open_datetime ASC
        """
    ).fetchall()

    total = len(rows)
    logger.info("Base amount enrichment target: %d rows", total)
    logger.info(
        "Estimated lower-bound duration: about %.0f minutes (%.2f sec per notice)",
        total * SLEEP_OK / 60,
        SLEEP_OK,
    )

    success = 0
    empty = 0
    fail = 0
    consecutive_429 = 0

    for index, row in enumerate(rows, start=1):
        notice_no = row["notice_no"]

        if index % LOG_INTERVAL == 0 or index == 1:
            pct = (index / total * 100) if total else 100.0
            logger.info(
                "[%d/%d %.1f%%] success=%d empty=%d fail=%d",
                index,
                total,
                pct,
                success,
                empty,
                fail,
            )

        try:
            items = fetch_bid_notice_by_no(notice_no, max_retries=1)
            consecutive_429 = 0

            if not items:
                empty += 1
                time.sleep(SLEEP_EMPTY)
                continue

            saved = False
            for item in items:
                record = normalise_bid_notice_item(item)
                if record.get("base_amount") and record["base_amount"] > 0:
                    upsert_tender(conn, record)
                    success += 1
                    saved = True
                    break

            if not saved:
                empty += 1

            if index % BATCH_COMMIT == 0:
                conn.commit()
                logger.info("Commit checkpoint after %d rows", index)

            time.sleep(SLEEP_OK)

        except Exception as exc:
            error_text = str(exc)
            is_rate_limit = (
                "429" in error_text
                or "Too Many" in error_text
                or "rate" in error_text.lower()
            )

            if is_rate_limit:
                consecutive_429 += 1
                wait_seconds = SLEEP_429 * min(consecutive_429, RETRY_429_MAX)
                logger.warning(
                    "429/rate-limit detected (#%d). Waiting %d seconds before retry.",
                    consecutive_429,
                    wait_seconds,
                )
                conn.commit()
                time.sleep(wait_seconds)

                try:
                    retry_items = fetch_bid_notice_by_no(notice_no, max_retries=1)
                    if retry_items:
                        for item in retry_items:
                            record = normalise_bid_notice_item(item)
                            if record.get("base_amount") and record["base_amount"] > 0:
                                upsert_tender(conn, record)
                                success += 1
                                break
                        else:
                            empty += 1
                    else:
                        empty += 1
                except Exception:
                    fail += 1
            else:
                logger.debug("Failed notice [%s]: %s", notice_no, exc)
                fail += 1
                time.sleep(SLEEP_ERROR)

    conn.commit()
    conn.close()

    logger.info("=" * 60)
    logger.info("Base amount enrichment complete")
    logger.info("  success: %d", success)
    logger.info("  empty:   %d", empty)
    logger.info("  fail:    %d", fail)
    logger.info("  total:   %d", total)
    logger.info("=" * 60)

    if retrain and success > 0:
        logger.info("Starting retrain for the default Gyeonggi slice")
        from auctionmaster.train import run_train

        bundle = run_train(
            db_path=db_path,
            model_path=MODEL_PATH,
            filter_regions=[DEFAULT_REGION_FILTER],
            filter_work_types=[],
        )
        if bundle:
            stats = bundle["train_stats"]
            logger.info(
                "Retrain complete: Train=%d Test=%d MAE=%.5f RMSE=%.5f Valid=%.1f%%",
                stats["n_train"],
                stats["n_test"],
                stats.get("test_mae", 0.0),
                stats.get("test_rmse", 0.0),
                stats.get("sim_valid_rate", 0.0) * 100,
            )
        else:
            logger.warning("Retrain failed because no suitable training set was available.")

    return {"success": success, "empty": empty, "fail": fail, "total": total}


if __name__ == "__main__":
    run()
