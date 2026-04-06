"""Smoke tests for saved report snapshot history."""

from __future__ import annotations

import argparse
import io
import json
import shutil
import unittest
import uuid
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from auctionmaster import cli, train
from auctionmaster.db import db_session, init_db, list_report_snapshots, upsert_reserve_price, upsert_tender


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


def _seed_quality_rows(db_path: Path) -> None:
    init_db(str(db_path))
    with db_session(str(db_path)) as conn:
        upsert_tender(
            conn,
            {
                "notice_no": "QUALITY-001",
                "notice_ord": "000",
                "notice_name": "Quality notice 1",
                "org_name": "Sample City Office",
                "region": "Gyeonggi",
                "work_type": "Landscape construction",
                "base_amount": 100000000,
                "open_datetime": "2026-03-01 09:00:00",
                "est_price": 95000000,
                "win_bid": 91000000,
                "bidders_count": 10,
                "lower_rate": 89.745,
                "openg_corp_info": "corp^1^owner^91000000^95.79",
            },
        )
        upsert_tender(
            conn,
            {
                "notice_no": "QUALITY-002",
                "notice_ord": "000",
                "notice_name": "Quality notice 2",
                "org_name": "Sample Water Office",
                "region": "Gyeonggi",
                "work_type": "",
                "base_amount": 200000000,
                "open_datetime": "2026-03-02 09:00:00",
                "est_price": 400000000,
                "lower_rate": 101.0,
            },
        )
        upsert_reserve_price(
            conn,
            {
                "notice_no": "QUALITY-001",
                "notice_ord": "000",
                "seq_no": 1,
                "reserve_price": 95100000,
            },
        )


def _seed_training_rows(db_path: Path, count: int = 12) -> None:
    init_db(str(db_path))
    with db_session(str(db_path)) as conn:
        for index in range(count):
            base_amount = 100_000_000 + index * 1_500_000
            est_price = base_amount * (0.92 + index * 0.0015)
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
                    "open_datetime": f"2026-03-{index + 1:02d} 09:00:00",
                    "est_price": float(est_price),
                    "lower_rate": 89.745,
                },
            )


class ReportHistorySmokeTests(unittest.TestCase):
    def test_quality_report_save_persists_snapshot_and_renders_history(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "quality.db"
            _seed_quality_rows(db_path)

            quality_args = argparse.Namespace(
                db=str(db_path),
                format="text",
                output=None,
                min_training_rows=5,
                save=True,
            )
            history_args = argparse.Namespace(
                db=str(db_path),
                report_type="quality",
                limit=10,
                format="text",
                output=None,
            )
            output = io.StringIO()

            self.assertEqual(cli.cmd_quality_report(quality_args), 0)

            with db_session(str(db_path)) as conn:
                snapshots = list_report_snapshots(conn, report_type="quality", limit=5)
            self.assertEqual(len(snapshots), 1)
            self.assertEqual(snapshots[0]["summary"]["training_ready_rows"], 2)

            with redirect_stdout(output):
                exit_code = cli.cmd_report_history(history_args)

            self.assertEqual(exit_code, 0)
            rendered = output.getvalue()
            self.assertIn("AuctionMaster Report Snapshot History", rendered)
            self.assertIn("quality", rendered)

    def test_quality_report_compares_against_latest_snapshot(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "quality-compare.db"
            _seed_quality_rows(db_path)

            save_args = argparse.Namespace(
                db=str(db_path),
                format="text",
                output=None,
                min_training_rows=5,
                save=True,
            )
            compare_args = argparse.Namespace(
                db=str(db_path),
                format="text",
                output=None,
                min_training_rows=5,
                save=False,
            )
            output = io.StringIO()

            self.assertEqual(cli.cmd_quality_report(save_args), 0)
            with db_session(str(db_path)) as conn:
                upsert_tender(
                    conn,
                    {
                        "notice_no": "QUALITY-003",
                        "notice_ord": "000",
                        "notice_name": "Quality notice 3",
                        "org_name": "Sample River Office",
                        "region": "Gyeonggi",
                        "work_type": "Landscape construction",
                        "base_amount": 150000000,
                        "open_datetime": "2026-03-03 09:00:00",
                        "est_price": 145000000,
                        "lower_rate": 89.745,
                    },
                )

            with redirect_stdout(output):
                exit_code = cli.cmd_quality_report(compare_args)

            self.assertEqual(exit_code, 0)
            rendered = output.getvalue()
            self.assertIn("Compared To Latest Snapshot", rendered)
            self.assertIn("Tenders", rendered)
            self.assertIn("+1", rendered)

    def test_quality_report_can_compare_against_selected_snapshot(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "quality-selected.db"
            output_path = tmp_path / "quality-selected.json"
            _seed_quality_rows(db_path)

            save_args = argparse.Namespace(
                db=str(db_path),
                format="text",
                output=None,
                min_training_rows=5,
                save=True,
                compare_snapshot_id=None,
            )

            self.assertEqual(cli.cmd_quality_report(save_args), 0)

            with db_session(str(db_path)) as conn:
                upsert_tender(
                    conn,
                    {
                        "notice_no": "QUALITY-003",
                        "notice_ord": "000",
                        "notice_name": "Quality notice 3",
                        "org_name": "Sample River Office",
                        "region": "Gyeonggi",
                        "work_type": "Landscape construction",
                        "base_amount": 150000000,
                        "open_datetime": "2026-03-03 09:00:00",
                        "est_price": 145000000,
                        "lower_rate": 89.745,
                    },
                )

            self.assertEqual(cli.cmd_quality_report(save_args), 0)

            with db_session(str(db_path)) as conn:
                upsert_tender(
                    conn,
                    {
                        "notice_no": "QUALITY-004",
                        "notice_ord": "000",
                        "notice_name": "Quality notice 4",
                        "org_name": "Sample Forest Office",
                        "region": "Gyeonggi",
                        "work_type": "Landscape construction",
                        "base_amount": 175000000,
                        "open_datetime": "2026-03-04 09:00:00",
                        "est_price": 169000000,
                        "lower_rate": 89.745,
                    },
                )

            compare_args = argparse.Namespace(
                db=str(db_path),
                format="json",
                output=str(output_path),
                min_training_rows=5,
                save=False,
                compare_snapshot_id=1,
            )

            self.assertEqual(cli.cmd_quality_report(compare_args), 0)
            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["comparison"]["previous_snapshot_id"], 1)
            self.assertEqual(payload["comparison_mode"], "selected")

    def test_validation_report_save_persists_snapshot_and_history_json(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "validation.db"
            model_path = tmp_path / "model.pkl"
            history_path = tmp_path / "history.json"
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

            validation_args = argparse.Namespace(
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
                save=True,
            )
            history_args = argparse.Namespace(
                db=str(db_path),
                report_type="validation",
                limit=10,
                format="json",
                output=str(history_path),
            )

            self.assertEqual(cli.cmd_validation_report(validation_args), 0)

            with db_session(str(db_path)) as conn:
                snapshots = list_report_snapshots(conn, report_type="validation", limit=5)
            self.assertEqual(len(snapshots), 1)
            self.assertEqual(snapshots[0]["summary"]["evaluated_rows"], 5)

            self.assertEqual(cli.cmd_report_history(history_args), 0)
            payload = json.loads(history_path.read_text(encoding="utf-8"))
            self.assertEqual(len(payload), 1)
            self.assertEqual(payload[0]["report_type"], "validation")

    def test_validation_report_json_includes_comparison_to_latest_snapshot(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "validation-compare.db"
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

            save_args = argparse.Namespace(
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
                save=True,
            )
            compare_args = argparse.Namespace(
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
                save=False,
            )

            self.assertEqual(cli.cmd_validation_report(save_args), 0)
            self.assertEqual(cli.cmd_validation_report(compare_args), 0)
            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertIn("comparison", payload)
            self.assertEqual(payload["comparison"]["previous_snapshot_id"], 1)
            self.assertGreaterEqual(len(payload["comparison"]["metrics"]), 1)

    def test_snapshot_compare_outputs_selected_saved_quality_diff(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "snapshot-compare.db"
            output_path = tmp_path / "snapshot-compare.json"
            _seed_quality_rows(db_path)

            save_args = argparse.Namespace(
                db=str(db_path),
                format="text",
                output=None,
                min_training_rows=5,
                save=True,
                compare_snapshot_id=None,
            )
            self.assertEqual(cli.cmd_quality_report(save_args), 0)

            with db_session(str(db_path)) as conn:
                upsert_tender(
                    conn,
                    {
                        "notice_no": "QUALITY-003",
                        "notice_ord": "000",
                        "notice_name": "Quality notice 3",
                        "org_name": "Sample River Office",
                        "region": "Gyeonggi",
                        "work_type": "Landscape construction",
                        "base_amount": 150000000,
                        "open_datetime": "2026-03-03 09:00:00",
                        "est_price": 145000000,
                        "lower_rate": 89.745,
                    },
                )

            self.assertEqual(cli.cmd_quality_report(save_args), 0)

            compare_args = argparse.Namespace(
                db=str(db_path),
                report_type="quality",
                current_id=2,
                previous_id=1,
                format="json",
                output=str(output_path),
            )
            self.assertEqual(cli.cmd_snapshot_compare(compare_args), 0)
            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["comparison"]["current_snapshot_id"], 2)
            self.assertEqual(payload["comparison"]["previous_snapshot_id"], 1)
            self.assertGreaterEqual(len(payload["comparison"]["metrics"]), 1)

    def test_validation_trend_reports_saved_snapshot_movement(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "validation-trend.db"
            model_path = tmp_path / "model.pkl"
            output_path = tmp_path / "validation-trend.json"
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

            save_args_short = argparse.Namespace(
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
                save=True,
                compare_snapshot_id=None,
            )
            save_args_long = argparse.Namespace(
                db=str(db_path),
                model=str(model_path),
                format="text",
                output=None,
                filter_region=[],
                filter_work_type=[],
                date_start=None,
                date_end=None,
                max_rows=10,
                mc_samples=100,
                tick=1,
                save=True,
                compare_snapshot_id=None,
            )
            trend_args = argparse.Namespace(
                db=str(db_path),
                limit=10,
                format="json",
                output=str(output_path),
            )

            self.assertEqual(cli.cmd_validation_report(save_args_short), 0)
            self.assertEqual(cli.cmd_validation_report(save_args_long), 0)
            self.assertEqual(cli.cmd_validation_trend(trend_args), 0)

            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["snapshots_considered"], 2)
            self.assertEqual(len(payload["history"]), 2)
            self.assertGreaterEqual(len(payload["signals"]), 1)


if __name__ == "__main__":
    unittest.main()
