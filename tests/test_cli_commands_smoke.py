"""Smoke tests for additional CLI command paths."""

from __future__ import annotations

import argparse
import io
import json
import shutil
import unittest
import uuid
from contextlib import contextmanager, redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import patch

from auctionmaster import cli
from auctionmaster.db import create_build_run, create_train_run, db_session, init_db, upsert_tender


TEST_TEMP_ROOT = Path(__file__).resolve().parents[1] / ".tmp_test"


@contextmanager
def sandbox_workdir():
    TEST_TEMP_ROOT.mkdir(exist_ok=True)
    path = TEST_TEMP_ROOT / f"run_{uuid.uuid4().hex}"
    path.mkdir(parents=True, exist_ok=False)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


class BuildCliSmokeTests(unittest.TestCase):
    def test_cmd_build_passes_parsed_dates_to_ingest(self) -> None:
        args = argparse.Namespace(
            start="20260301",
            end="20260307",
            db="test.db",
            enrich=True,
            chunk=5,
            filter_region=["Gyeonggi"],
        )

        with patch("auctionmaster.ingest.run_build") as run_build:
            exit_code = cli.cmd_build(args)

        self.assertEqual(exit_code, 0)
        kwargs = run_build.call_args.kwargs
        self.assertEqual(kwargs["start"], date(2026, 3, 1))
        self.assertEqual(kwargs["end"], date(2026, 3, 7))
        self.assertEqual(kwargs["db_path"], "test.db")
        self.assertEqual(kwargs["chunk_days"], 5)
        self.assertEqual(kwargs["filter_regions"], ["Gyeonggi"])
        self.assertTrue(kwargs["enrich_notices"])

    def test_cmd_build_rejects_reversed_dates(self) -> None:
        args = argparse.Namespace(
            start="20260308",
            end="20260307",
            db="test.db",
            enrich=False,
            chunk=7,
            filter_region=[],
        )

        exit_code = cli.cmd_build(args)
        self.assertEqual(exit_code, 1)


class RecommendCliSmokeTests(unittest.TestCase):
    def test_cmd_recommend_writes_output_json(self) -> None:
        with sandbox_workdir() as tmp_path:
            output_path = tmp_path / "recommendation.json"
            args = argparse.Namespace(
                model=None,
                lower_rate="89.745",
                tick=100,
                notice_json=None,
                data=json.dumps(
                    {
                        "notice_name": "CLI smoke notice",
                        "org_name": "Sample City Office",
                        "base_amount": 100000000,
                    }
                ),
                output=str(output_path),
            )
            fake_result = {
                "lower_rate": 0.89745,
                "base_amount": 100000000.0,
                "est_price_hat": 95500000.0,
                "lower_limit_hat": 85706475.0,
                "bid_recommended": 90000100.0,
                "bid_rate_est": 94.2409,
                "q20": 0.93,
                "q50": 0.955,
                "q80": 0.98,
                "safety_margin": 0.004,
                "mc_p_valid": 0.91,
                "mc_p_inv_below": 0.06,
                "mc_p_inv_above": 0.03,
                "mc_best_delta": 1200.0,
                "p_ratio_stats": {"q10": 0.92, "q50": 0.955, "q90": 0.99},
            }

            with patch("auctionmaster.recommend.recommend_bid", return_value=fake_result):
                exit_code = cli.cmd_recommend(args)

            self.assertEqual(exit_code, 0)
            self.assertTrue(output_path.exists())
            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["bid_recommended"], 90000100.0)
            self.assertEqual(payload["p_ratio_stats"]["q50"], 0.955)


class StatsCliSmokeTests(unittest.TestCase):
    def test_cmd_stats_prints_database_summary(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "stats.db"
            init_db(str(db_path))

            with db_session(str(db_path)) as conn:
                upsert_tender(
                    conn,
                    {
                        "notice_no": "STAT-001",
                        "notice_ord": "000",
                        "notice_name": "Stats notice",
                        "org_name": "Sample City Office",
                        "region": "Gyeonggi",
                        "work_type": "Landscape construction",
                        "base_amount": 120000000,
                        "open_datetime": "2026-03-21 09:00:00",
                        "est_price": 114000000,
                    },
                )

            output = io.StringIO()
            args = argparse.Namespace(db=str(db_path))

            with redirect_stdout(output):
                exit_code = cli.cmd_stats(args)

            self.assertEqual(exit_code, 0)
            rendered = output.getvalue()
            self.assertIn("Total tenders", rendered)
            self.assertIn(str(db_path), rendered)
            self.assertIn("1", rendered)


class RunHistoryCliSmokeTests(unittest.TestCase):
    def test_cmd_run_history_prints_text_output(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "runs.db"
            init_db(str(db_path))

            with db_session(str(db_path)) as conn:
                create_build_run(
                    conn,
                    {
                        "started_at": "2026-04-01T00:00:00+00:00",
                        "completed_at": "2026-04-01T00:05:00+00:00",
                        "status": "completed",
                        "db_path": str(db_path),
                        "start_date": "2026-04-01",
                        "end_date": "2026-04-01",
                        "filter_regions": ["Gyeonggi"],
                        "opening_rows": 5,
                        "reserve_price_rows": 4,
                        "award_rows": 3,
                        "total_tenders_after": 5,
                    },
                )
                create_train_run(
                    conn,
                    {
                        "started_at": "2026-04-01T01:00:00+00:00",
                        "completed_at": "2026-04-01T01:03:00+00:00",
                        "status": "completed",
                        "db_path": str(db_path),
                        "model_path": str(tmp_path / "model.pkl"),
                        "filter_regions": ["Gyeonggi"],
                        "filter_work_types": ["Landscape construction"],
                        "raw_training_rows": 12,
                        "prepared_rows": 12,
                        "sim_valid_rate": 0.91,
                        "test_mae": 0.0042,
                    },
                )

            args = argparse.Namespace(
                db=str(db_path),
                run_type="all",
                limit=5,
                format="text",
                output=None,
            )
            output = io.StringIO()

            with redirect_stdout(output):
                exit_code = cli.cmd_run_history(args)

            self.assertEqual(exit_code, 0)
            rendered = output.getvalue()
            self.assertIn("AuctionMaster Pipeline Run History", rendered)
            self.assertIn("Build Runs", rendered)
            self.assertIn("Train Runs", rendered)
            self.assertIn("completed", rendered)

    def test_cmd_run_history_writes_json_for_filtered_type(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "runs.json.db"
            output_path = tmp_path / "run-history.json"
            init_db(str(db_path))

            with db_session(str(db_path)) as conn:
                create_train_run(
                    conn,
                    {
                        "started_at": "2026-04-02T01:00:00+00:00",
                        "completed_at": "2026-04-02T01:03:00+00:00",
                        "status": "failed",
                        "db_path": str(db_path),
                        "model_path": str(tmp_path / "model.pkl"),
                        "filter_regions": [],
                        "filter_work_types": [],
                        "error_message": "sample failure",
                    },
                )

            args = argparse.Namespace(
                db=str(db_path),
                run_type="train",
                limit=5,
                format="json",
                output=str(output_path),
            )

            exit_code = cli.cmd_run_history(args)

            self.assertEqual(exit_code, 0)
            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["build_runs"], [])
            self.assertEqual(len(payload["train_runs"]), 1)
            self.assertEqual(payload["train_runs"][0]["status"], "failed")


if __name__ == "__main__":
    unittest.main()
