"""Smoke tests for retrospective validation reporting."""

from __future__ import annotations

import argparse
import io
import json
import shutil
import unittest
import uuid
from contextlib import contextmanager, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from auctionmaster import cli, train
from auctionmaster.db import db_session, init_db, upsert_tender
from auctionmaster.validation import build_validation_report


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


def _seed_training_rows(db_path: Path, count: int = 12) -> None:
    init_db(str(db_path))
    with db_session(str(db_path)) as conn:
        start_dt = datetime(2026, 1, 5, 9, 0, 0)
        for index in range(count):
            base_amount = 100_000_000 + index * 1_500_000
            est_price = base_amount * (0.92 + index * 0.0015)
            open_dt = start_dt + timedelta(days=index * 11)
            upsert_tender(
                conn,
                {
                    "notice_no": f"VAL-{index:03d}",
                    "notice_ord": "000",
                    "notice_name": f"Validation notice {index}",
                    "org_name": "Sample City Office",
                    "region": "Gyeonggi",
                    "work_type": "Landscape construction",
                    "base_amount": float(base_amount),
                    "open_datetime": open_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "est_price": float(est_price),
                    "lower_rate": 89.745,
                },
            )


class ValidationReportSmokeTests(unittest.TestCase):
    def test_build_validation_report_uses_latest_train_metadata_defaults(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "validation.db"
            model_path = tmp_path / "model.pkl"
            _seed_training_rows(db_path)

            with (
                patch.object(train, "N_ESTIMATORS", 5),
                patch.object(train, "MAX_DEPTH", 2),
                patch.object(train, "MIN_SAMPLES_LEAF", 1),
                patch.object(train, "LEARNING_RATE", 0.1),
                patch.object(train, "SUBSAMPLE", 1.0),
            ):
                train.run_train(
                    db_path=str(db_path),
                    model_path=str(model_path),
                    filter_regions=["Gyeonggi"],
                    filter_work_types=["Landscape construction"],
                )

            with db_session(str(db_path)) as conn:
                report = build_validation_report(
                    conn,
                    model_path=str(model_path),
                    max_rows=5,
                    n_mc_samples=100,
                )

            self.assertEqual(report["scope"]["filter_source"], "latest_train_run")
            self.assertEqual(report["scope"]["evaluated_rows"], 5)
            self.assertTrue(report["scope"]["sampled"])
            self.assertIn("q50_coverage", report["calibration"])
            self.assertIn("valid_rate", report["backtest"])
            self.assertIsNotNone(report["recent_train_run"])
            self.assertGreaterEqual(len(report["periods"]), 1)
            self.assertIn("drift_summary", report)
            self.assertIn(report["drift_summary"]["status"], {"stable", "watch", "alert"})
            self.assertGreaterEqual(len(report["drift_summary"]["signals"]), 1)

    def test_cmd_validation_report_prints_text_output(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "validation.db"
            model_path = tmp_path / "model.pkl"
            _seed_training_rows(db_path)

            with (
                patch.object(train, "N_ESTIMATORS", 5),
                patch.object(train, "MAX_DEPTH", 2),
                patch.object(train, "MIN_SAMPLES_LEAF", 1),
                patch.object(train, "LEARNING_RATE", 0.1),
                patch.object(train, "SUBSAMPLE", 1.0),
            ):
                train.run_train(
                    db_path=str(db_path),
                    model_path=str(model_path),
                    filter_regions=["Gyeonggi"],
                    filter_work_types=["Landscape construction"],
                )

            args = argparse.Namespace(
                db=str(db_path),
                model=str(model_path),
                format="text",
                output=None,
                filter_region=[],
                filter_work_type=[],
                date_start=None,
                date_end=None,
                max_rows=5,
                mc_samples=100,
                tick=1,
            )
            output = io.StringIO()

            with redirect_stdout(output):
                exit_code = cli.cmd_validation_report(args)

            self.assertEqual(exit_code, 0)
            rendered = output.getvalue()
            self.assertIn("AuctionMaster Validation Report", rendered)
            self.assertIn("Calibration", rendered)
            self.assertIn("Backtest", rendered)
            self.assertIn("Monthly Drift", rendered)

    def test_cmd_validation_report_writes_json_output(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "validation.db"
            model_path = tmp_path / "model.pkl"
            output_path = tmp_path / "validation.json"
            _seed_training_rows(db_path)

            with (
                patch.object(train, "N_ESTIMATORS", 5),
                patch.object(train, "MAX_DEPTH", 2),
                patch.object(train, "MIN_SAMPLES_LEAF", 1),
                patch.object(train, "LEARNING_RATE", 0.1),
                patch.object(train, "SUBSAMPLE", 1.0),
            ):
                train.run_train(
                    db_path=str(db_path),
                    model_path=str(model_path),
                    filter_regions=["Gyeonggi"],
                    filter_work_types=["Landscape construction"],
                )

            args = argparse.Namespace(
                db=str(db_path),
                model=str(model_path),
                format="json",
                output=str(output_path),
                filter_region=[],
                filter_work_type=[],
                date_start=None,
                date_end=None,
                max_rows=5,
                mc_samples=100,
                tick=1,
            )

            exit_code = cli.cmd_validation_report(args)

            self.assertEqual(exit_code, 0)
            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["scope"]["evaluated_rows"], 5)
            self.assertIn("calibration", payload)
            self.assertIn("backtest", payload)
            self.assertIn("drift_summary", payload)


if __name__ == "__main__":
    unittest.main()
