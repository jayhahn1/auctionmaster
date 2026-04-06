"""Incremental collection helper for AuctionMaster.

This script automates a simple operator flow:

1. read the last collected end date from `auto_collector_state.json`
2. collect the next missing date range up to yesterday
3. optionally retrain the model after a successful build
4. write the updated state back to disk

It supports one-shot execution for cron/LaunchAgent usage and an optional loop
mode for long-running local operation.
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

STATE_FILE = REPO_ROOT / "auto_collector_state.json"
LOG_FILE = REPO_ROOT / "auto_collector.log"

KST = timezone(timedelta(hours=9))
DEFAULT_START = date(2026, 1, 1)
FILTER_REGION = "\uacbd\uae30"
TRAIN_AFTER_BUILD = True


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


def _yesterday() -> date:
    """Return yesterday in Korea Standard Time."""
    return datetime.now(KST).date() - timedelta(days=1)


def _load_state() -> dict:
    """Load the incremental collection state from disk."""
    if not STATE_FILE.exists():
        return {}

    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Could not read %s (%s). Starting from an empty state.", STATE_FILE, exc)
        return {}


def _save_state(state: dict) -> None:
    """Persist the incremental collection state."""
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _get_last_end_date(state: dict) -> date:
    """Return the last successful collection end date.

    If the state file is missing or invalid, the day before `DEFAULT_START` is
    returned so that the next run begins at `DEFAULT_START`.
    """
    raw = state.get("last_end")
    if raw:
        try:
            return date.fromisoformat(raw)
        except ValueError:
            logger.warning("Invalid last_end value in state file: %s", raw)

    return DEFAULT_START - timedelta(days=1)


def _run_build(start: date, end: date) -> int:
    """Run `main.py build` and tee output to a dated log file."""
    command = [
        sys.executable,
        str(REPO_ROOT / "main.py"),
        "build",
        "--start",
        start.strftime("%Y%m%d"),
        "--end",
        end.strftime("%Y%m%d"),
        "--enrich",
        "--filter-region",
        FILTER_REGION,
    ]
    logger.info("Running build for %s -> %s", start, end)
    logger.info("Command: %s", " ".join(command))

    build_log_path = REPO_ROOT / f"build_{start.strftime('%Y%m%d')}_{end.strftime('%Y%m%d')}.log"
    try:
        with build_log_path.open("w", encoding="utf-8") as log_file:
            process = subprocess.Popen(
                command,
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )
            assert process.stdout is not None

            for line in process.stdout:
                sys.stdout.write(line)
                sys.stdout.flush()
                log_file.write(line)
                log_file.flush()

            process.wait()
        return process.returncode
    except Exception as exc:
        logger.error("Build execution failed: %s", exc)
        return 1


def _run_train() -> int:
    """Run `main.py train` using the default region filter."""
    command = [
        sys.executable,
        str(REPO_ROOT / "main.py"),
        "train",
        "--filter-region",
        FILTER_REGION,
    ]
    logger.info("Running train")
    logger.info("Command: %s", " ".join(command))

    try:
        process = subprocess.run(
            command,
            cwd=str(REPO_ROOT),
            stdout=sys.stdout,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            check=False,
        )
        return process.returncode
    except Exception as exc:
        logger.error("Train execution failed: %s", exc)
        return 1


def collect_once(force_start: date | None = None, force_end: date | None = None) -> bool:
    """Run one incremental collection cycle."""
    state = _load_state()
    end_date = force_end or _yesterday()

    if force_start:
        start_date = force_start
    else:
        start_date = _get_last_end_date(state) + timedelta(days=1)

    logger.info("=" * 60)
    logger.info("Incremental collection start (%s)", datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"))
    logger.info("Collection window: %s -> %s", start_date, end_date)
    logger.info("=" * 60)

    if start_date > end_date:
        logger.info("No missing range to collect (start=%s > end=%s).", start_date, end_date)
        return False

    build_rc = _run_build(start_date, end_date)
    if build_rc != 0:
        logger.error("Build failed (rc=%d). State file was not updated.", build_rc)
        return False

    logger.info("Build completed successfully.")
    state["last_start"] = start_date.isoformat()
    state["last_end"] = end_date.isoformat()
    state["last_run"] = datetime.now(KST).isoformat()
    _save_state(state)
    logger.info("State updated: last_end=%s", end_date)

    if TRAIN_AFTER_BUILD:
        train_rc = _run_train()
        if train_rc == 0:
            logger.info("Retraining completed successfully.")
        else:
            logger.warning("Retraining failed (rc=%d). The previous model remains in place.", train_rc)

    logger.info("Collection cycle complete.")
    return True


def collect_loop(interval_seconds: int) -> None:
    """Repeat incremental collection forever, sleeping between runs."""
    logger.info(
        "Loop mode started (interval=%d seconds, %.1f hours)",
        interval_seconds,
        interval_seconds / 3600,
    )
    while True:
        try:
            collect_once()
        except Exception as exc:
            logger.error("Unexpected loop error: %s", exc, exc_info=True)

        next_run = datetime.now(KST) + timedelta(seconds=interval_seconds)
        logger.info("Next run: %s KST (%d seconds)", next_run.strftime("%Y-%m-%d %H:%M:%S"), interval_seconds)
        time.sleep(interval_seconds)


def _parse_date_arg(value: str) -> date:
    """Parse a CLI date argument in `YYYYMMDD` or `YYYY-MM-DD` format."""
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    raise argparse.ArgumentTypeError(
        f"Invalid date value: {value!r} (expected YYYYMMDD or YYYY-MM-DD)"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="auto_collector",
        description="Incremental G2B collection and retraining helper.",
    )
    parser.add_argument(
        "--start",
        type=_parse_date_arg,
        default=None,
        metavar="YYYYMMDD",
        help="Force the collection start date instead of reading the state file.",
    )
    parser.add_argument(
        "--end",
        type=_parse_date_arg,
        default=None,
        metavar="YYYYMMDD",
        help="Force the collection end date instead of using yesterday.",
    )
    parser.add_argument(
        "--loop",
        action="store_true",
        help="Keep collecting on a fixed interval.",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=86400,
        metavar="SECONDS",
        help="Loop interval in seconds. Default: 86400 (24 hours).",
    )
    args = parser.parse_args()

    if args.loop:
        collect_loop(args.interval)
    else:
        collect_once(force_start=args.start, force_end=args.end)


if __name__ == "__main__":
    main()
