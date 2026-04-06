"""Smoke tests for Streamlit-facing report loaders."""

from __future__ import annotations

import shutil
import unittest
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from auctionmaster import train
from auctionmaster.db import create_build_run, db_session, init_db, upsert_tender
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
        start_dt = datetime(2026, 1, 3, 9, 0, 0)
        for index in range(count):
            base_amount = 100_000_000 + index * 1_250_000
            est_price = base_amount * (0.92 + index * 0.001)
            open_dt = start_dt + timedelta(days=index * 10)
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
                    "open_datetime": open_dt.strftime("%Y-%m-%d %H:%M:%S"),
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
            self.assertIn("drift_summary", report)

    def test_save_and_load_report_history_round_trip(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "ui-history.db"
            _seed_training_rows(db_path)

            quality_report = ui_app.load_quality_report(
                db_path=str(db_path),
                min_training_rows=5,
            )
            self.assertIsNotNone(quality_report)

            snapshot_id = ui_app.save_report_snapshot_from_ui(
                "quality",
                quality_report,
                params={"min_training_rows": 5},
                db_path=str(db_path),
                label="quality smoke snapshot",
            )
            self.assertGreater(snapshot_id, 0)

            history = ui_app.load_report_history(
                report_type="quality",
                limit=5,
                db_path=str(db_path),
            )
            self.assertFalse(history.empty)
            self.assertEqual(history.iloc[0]["type"], "quality")
            self.assertEqual(history.iloc[0]["training_ready_rows"], 12)

    def test_load_quality_report_includes_comparison_after_snapshot_exists(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "ui-compare.db"
            _seed_training_rows(db_path)

            first_report = ui_app.load_quality_report(
                db_path=str(db_path),
                min_training_rows=5,
            )
            self.assertIsNotNone(first_report)
            snapshot_id = ui_app.save_report_snapshot_from_ui(
                "quality",
                first_report,
                params={"min_training_rows": 5},
                db_path=str(db_path),
                label="initial quality snapshot",
            )
            self.assertGreater(snapshot_id, 0)

            with db_session(str(db_path)) as conn:
                upsert_tender(
                    conn,
                    {
                        "notice_no": "UI-EXTRA-001",
                        "notice_ord": "000",
                        "notice_name": "UI extra notice",
                        "org_name": "Sample New Office",
                        "region": "Gyeonggi",
                        "work_type": "Landscape construction",
                        "base_amount": 123000000,
                        "open_datetime": "2026-03-30 09:00:00",
                        "est_price": 118000000,
                        "lower_rate": 89.745,
                    },
                )

            compared_report = ui_app.load_quality_report(
                db_path=str(db_path),
                min_training_rows=5,
            )
            self.assertIsNotNone(compared_report)
            self.assertIn("comparison", compared_report)
            self.assertEqual(compared_report["comparison"]["previous_snapshot_id"], snapshot_id)

            comparison_rows = ui_app.load_report_comparison_rows(compared_report)
            self.assertFalse(comparison_rows.empty)
            self.assertIn("delta", comparison_rows.columns)

    def test_load_quality_report_can_compare_selected_snapshot(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "ui-selected-compare.db"
            _seed_training_rows(db_path)

            first_report = ui_app.load_quality_report(
                db_path=str(db_path),
                min_training_rows=5,
            )
            self.assertIsNotNone(first_report)
            first_snapshot_id = ui_app.save_report_snapshot_from_ui(
                "quality",
                first_report,
                params={"min_training_rows": 5},
                db_path=str(db_path),
                label="first snapshot",
            )

            with db_session(str(db_path)) as conn:
                upsert_tender(
                    conn,
                    {
                        "notice_no": "UI-EXTRA-002",
                        "notice_ord": "000",
                        "notice_name": "UI extra notice 2",
                        "org_name": "Sample Later Office",
                        "region": "Gyeonggi",
                        "work_type": "Landscape construction",
                        "base_amount": 133000000,
                        "open_datetime": "2026-04-30 09:00:00",
                        "est_price": 127000000,
                        "lower_rate": 89.745,
                    },
                )

            second_report = ui_app.load_quality_report(
                db_path=str(db_path),
                min_training_rows=5,
            )
            self.assertIsNotNone(second_report)
            second_snapshot_id = ui_app.save_report_snapshot_from_ui(
                "quality",
                second_report,
                params={"min_training_rows": 5},
                db_path=str(db_path),
                label="second snapshot",
            )
            self.assertGreater(second_snapshot_id, first_snapshot_id)

            with db_session(str(db_path)) as conn:
                upsert_tender(
                    conn,
                    {
                        "notice_no": "UI-EXTRA-003",
                        "notice_ord": "000",
                        "notice_name": "UI extra notice 3",
                        "org_name": "Sample Latest Office",
                        "region": "Gyeonggi",
                        "work_type": "Landscape construction",
                        "base_amount": 143000000,
                        "open_datetime": "2026-05-07 09:00:00",
                        "est_price": 138000000,
                        "lower_rate": 89.745,
                    },
                )

            compared_report = ui_app.load_quality_report(
                db_path=str(db_path),
                min_training_rows=5,
                compare_snapshot_id=first_snapshot_id,
            )
            self.assertIsNotNone(compared_report)
            self.assertEqual(compared_report["comparison"]["previous_snapshot_id"], first_snapshot_id)
            self.assertEqual(compared_report["comparison_mode"], "selected")

    def test_load_snapshot_pair_comparison_returns_saved_pair_diff(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "ui-pair-compare.db"
            _seed_training_rows(db_path)

            first_report = ui_app.load_quality_report(
                db_path=str(db_path),
                min_training_rows=5,
            )
            self.assertIsNotNone(first_report)
            first_snapshot_id = ui_app.save_report_snapshot_from_ui(
                "quality",
                first_report,
                params={"min_training_rows": 5},
                db_path=str(db_path),
                label="first quality snapshot",
            )

            with db_session(str(db_path)) as conn:
                upsert_tender(
                    conn,
                    {
                        "notice_no": "UI-PAIR-001",
                        "notice_ord": "000",
                        "notice_name": "UI pair compare notice",
                        "org_name": "Sample Pair Office",
                        "region": "Gyeonggi",
                        "work_type": "Landscape construction",
                        "base_amount": 153000000,
                        "open_datetime": "2026-05-12 09:00:00",
                        "est_price": 148000000,
                        "lower_rate": 89.745,
                    },
                )

            second_report = ui_app.load_quality_report(
                db_path=str(db_path),
                min_training_rows=5,
            )
            self.assertIsNotNone(second_report)
            second_snapshot_id = ui_app.save_report_snapshot_from_ui(
                "quality",
                second_report,
                params={"min_training_rows": 5},
                db_path=str(db_path),
                label="second quality snapshot",
            )

            pair_payload = ui_app.load_snapshot_pair_comparison(
                "quality",
                current_snapshot_id=second_snapshot_id,
                previous_snapshot_id=first_snapshot_id,
                db_path=str(db_path),
            )
            self.assertIsNotNone(pair_payload)
            assert pair_payload is not None
            self.assertEqual(pair_payload["comparison"]["current_snapshot_id"], second_snapshot_id)
            self.assertEqual(pair_payload["comparison"]["previous_snapshot_id"], first_snapshot_id)
            pair_rows = ui_app.load_comparison_rows(pair_payload["comparison"])
            self.assertFalse(pair_rows.empty)
            self.assertIn("delta", pair_rows.columns)

    def test_load_validation_snapshot_trend_returns_saved_trend(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "ui-validation-trend.db"
            model_path = tmp_path / "ui-validation-trend-model.pkl"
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

            first_report = ui_app.load_validation_report(
                db_path=str(db_path),
                model_path=str(model_path),
                max_rows=5,
                n_mc_samples=100,
            )
            self.assertIsNotNone(first_report)
            ui_app.save_report_snapshot_from_ui(
                "validation",
                first_report,
                params={"max_rows": 5, "n_mc_samples": 100},
                db_path=str(db_path),
                model_path=str(model_path),
                label="validation short window",
            )

            second_report = ui_app.load_validation_report(
                db_path=str(db_path),
                model_path=str(model_path),
                max_rows=10,
                n_mc_samples=100,
            )
            self.assertIsNotNone(second_report)
            ui_app.save_report_snapshot_from_ui(
                "validation",
                second_report,
                params={"max_rows": 10, "n_mc_samples": 100},
                db_path=str(db_path),
                model_path=str(model_path),
                label="validation longer window",
            )

            trend = ui_app.load_validation_snapshot_trend(limit=10, db_path=str(db_path))
            self.assertIsNotNone(trend)
            assert trend is not None
            self.assertEqual(trend["snapshots_considered"], 2)
            trend_rows = ui_app.load_validation_snapshot_trend_rows(trend)
            self.assertFalse(trend_rows.empty)
            self.assertIn("severity", trend_rows.columns)

    def test_load_run_histories_returns_build_and_train_rows(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "ui-runs.db"
            model_path = tmp_path / "ui-runs-model.pkl"
            _seed_training_rows(db_path)

            with db_session(str(db_path)) as conn:
                create_build_run(
                    conn,
                    {
                        "started_at": "2026-03-01T00:00:00+00:00",
                        "completed_at": "2026-03-01T00:10:00+00:00",
                        "status": "completed",
                        "db_path": str(db_path),
                        "start_date": "2026-03-01",
                        "end_date": "2026-03-01",
                        "filter_regions": ["Gyeonggi"],
                        "opening_rows": 10,
                        "reserve_price_rows": 8,
                    },
                )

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

            build_history = ui_app.load_build_run_history(limit=5, db_path=str(db_path))
            train_history = ui_app.load_train_run_history(limit=5, db_path=str(db_path))

            self.assertFalse(build_history.empty)
            self.assertFalse(train_history.empty)
            self.assertEqual(build_history.iloc[0]["status"], "completed")
            self.assertEqual(train_history.iloc[0]["status"], "completed")


if __name__ == "__main__":
    unittest.main()
