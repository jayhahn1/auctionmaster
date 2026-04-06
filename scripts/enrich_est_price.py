"""Backfill `est_price` from `openg_corp_info` without making API calls.

The opening-corporation payload often contains both the provisional bid amount
and the corresponding bid rate. When those values are present, the estimated
price can be reconstructed with:

`est_price = bid_amount / (bid_rate / 100)`

This script updates tender rows that are still missing `est_price` and skips
reconstructed values whose `P_ratio` falls well outside the expected range.
"""

from __future__ import annotations

import logging
import sqlite3
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from auctionmaster.config import DB_PATH


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(str(REPO_ROOT / "enrich_est_price.log"), encoding="utf-8"),
    ],
)
logger = logging.getLogger(__name__)

P_RATIO_MIN = 0.60
P_RATIO_MAX = 1.10


def _parse_est_from_corp_info(corp_info: str) -> float | None:
    """Extract the estimated price from one `openg_corp_info` payload."""
    if not corp_info:
        return None

    try:
        first_entry = corp_info.split("|")[0].strip()
        parts = first_entry.split("^")
        if len(parts) < 5:
            return None

        bid_amount = float(parts[3].replace(",", "").strip())
        bid_rate = float(parts[4].replace(",", "").replace("%", "").strip())
        if bid_amount <= 0 or bid_rate <= 0 or bid_rate > 100:
            return None

        est_price = bid_amount / (bid_rate / 100.0)
        return est_price if est_price > 0 else None
    except (IndexError, ValueError, ZeroDivisionError):
        return None


def run(db_path: str = DB_PATH) -> dict:
    """Reconstruct and persist missing estimated prices."""
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    rows = conn.execute(
        """
        SELECT notice_no, notice_ord, open_datetime, openg_corp_info
        FROM tenders
        WHERE (est_price IS NULL OR est_price = 0)
          AND openg_corp_info IS NOT NULL
          AND openg_corp_info != ''
        ORDER BY open_datetime
        """
    ).fetchall()

    total = len(rows)
    updated = 0
    skipped = 0
    invalid = 0

    logger.info("Est-price reconstruction target: %d rows", total)

    for row in rows:
        est_price = _parse_est_from_corp_info(row["openg_corp_info"])
        if est_price is None:
            skipped += 1
            continue

        base_amount_row = conn.execute(
            "SELECT base_amount FROM tenders WHERE notice_no=? AND notice_ord=?",
            (row["notice_no"], row["notice_ord"]),
        ).fetchone()
        base_amount = base_amount_row["base_amount"] if base_amount_row else None

        if base_amount and base_amount > 0:
            p_ratio = est_price / base_amount
            if not (P_RATIO_MIN <= p_ratio <= P_RATIO_MAX):
                invalid += 1
                continue

        conn.execute(
            """
            UPDATE tenders
            SET est_price = ?, updated_at = CURRENT_TIMESTAMP
            WHERE notice_no = ? AND notice_ord = ?
            """,
            (est_price, row["notice_no"], row["notice_ord"]),
        )
        updated += 1

    conn.commit()
    conn.close()

    logger.info(
        "Complete | updated=%d skipped=%d invalid=%d total=%d",
        updated,
        skipped,
        invalid,
        total,
    )
    return {
        "updated": updated,
        "skipped": skipped,
        "invalid": invalid,
        "total": total,
    }


if __name__ == "__main__":
    result = run()
    print()
    print("=" * 50)
    print("  est_price reconstruction complete")
    print(f"  updated: {result['updated']:,}")
    print(f"  skipped: {result['skipped']:,}")
    print(f"  invalid: {result['invalid']:,}")
    print("=" * 50)
