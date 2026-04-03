"""Smoke tests for Streamlit-facing report loaders."""

from __future__ import annotations

import shutil
import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from auctionmaster import train
from auctionmaster.db import db_session, init_db, upsert_tender
from auctionmaster.ui import app as ui_app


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
        for index in range(count):
            base_amount = 100_000_000 + index * 1_250_000
            est_price = base_amount * (0.92 + index * 0.001)
            upsert_tender(
                conn,
                {
                    "notice_no": f"UI-{index:03d}",
                    "notice_ord": "000",
                    "notice_name": f"UI validation notice {index}",
                    "org_name": "Sample City Office",
                    "region": "Gyeonggi",
                    "work_type": "Landscape construction",
                    "base_amount": float(base_amount),
                    "open_datetime": f"2026-03-{index + 1:02d} 09:00:00",
                    "est_price": float(est_price),
                    "lower_rate": 89.745,
                },
            )


class UiReportSmokeTests(unittest.TestCase):
    def test_load_quality_report_returns_report_for_existing_db(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "ui-quality.db"
            _seed_training_rows(db_path)

            report = ui_app.load_quality_report(
                db_path=str(db_path),
                min_training_rows=5,
            )

            self.assertIsNotNone(report)
            self.assertEqual(report["totals"]["tenders"], 12)
            self.assertIn("training", report)

    def test_load_validation_report_returns_snapshot_for_existing_db_and_model(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "ui-validation.db"
            model_path = tmp_path / "ui-model.pkl"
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

            report = ui_app.load_validation_report(
                db_path=str(db_path),
                model_path=str(model_path),
                max_rows=5,
                n_mc_samples=100,
            )

            self.assertIsNotNone(report)
            self.assertEqual(report["scope"]["evaluated_rows"], 5)
            self.assertIn("backtest", report)
            self.assertIn("calibration", report)


if __name__ == "__main__":
    unittest.main()
