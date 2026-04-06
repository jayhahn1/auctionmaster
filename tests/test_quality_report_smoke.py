"""Smoke tests for the database quality report flow."""

from __future__ import annotations

import argparse
import io
import json
import shutil
import unittest
import uuid
from contextlib import contextmanager, redirect_stdout
from pathlib import Path

from auctionmaster import cli
from auctionmaster.db import db_session, init_db, upsert_reserve_price, upsert_tender
from auctionmaster.quality import build_quality_report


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


class QualityReportSmokeTests(unittest.TestCase):
    def test_build_quality_report_returns_expected_metrics(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "quality.db"
            _seed_quality_rows(db_path)

            with db_session(str(db_path)) as conn:
                report = build_quality_report(conn, min_training_rows=5)

            self.assertEqual(report["totals"]["tenders"], 2)
            self.assertEqual(report["training"]["ready_rows"], 2)
            self.assertEqual(report["anomalies"]["p_ratio_out_of_range"], 1)
            self.assertEqual(report["anomalies"]["lower_rate_out_of_range"], 1)
            self.assertEqual(report["reserve_prices"]["covered_tenders"], 1)
            self.assertGreaterEqual(len(report["warnings"]), 1)

    def test_cmd_quality_report_prints_text_output(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "quality.db"
            _seed_quality_rows(db_path)
            args = argparse.Namespace(
                db=str(db_path),
                format="text",
                output=None,
                min_training_rows=5,
            )
            output = io.StringIO()

            with redirect_stdout(output):
                exit_code = cli.cmd_quality_report(args)

            self.assertEqual(exit_code, 0)
            rendered = output.getvalue()
            self.assertIn("AuctionMaster Data Quality Report", rendered)
            self.assertIn("Training-ready", rendered)
            self.assertIn("Warnings", rendered)

    def test_cmd_quality_report_writes_json_output(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "quality.db"
            output_path = tmp_path / "quality.json"
            _seed_quality_rows(db_path)
            args = argparse.Namespace(
                db=str(db_path),
                format="json",
                output=str(output_path),
                min_training_rows=5,
            )

            exit_code = cli.cmd_quality_report(args)

            self.assertEqual(exit_code, 0)
            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["totals"]["tenders"], 2)
            self.assertEqual(payload["anomalies"]["lower_rate_out_of_range"], 1)


if __name__ == "__main__":
    unittest.main()
