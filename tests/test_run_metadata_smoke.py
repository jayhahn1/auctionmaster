"""Smoke tests for build/train metadata persistence."""

from __future__ import annotations

import shutil
import unittest
import uuid
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from unittest.mock import patch

from auctionmaster import ingest, train
from auctionmaster.db import (
    create_build_run,
    create_train_run,
    db_session,
    get_latest_build_run,
    get_latest_train_run,
    init_db,
    list_build_runs,
    list_train_runs,
    upsert_tender,
)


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
            base_amount = 100_000_000 + index * 1_000_000
            est_price = base_amount * (0.92 + index * 0.001)
            upsert_tender(
                conn,
                {
                    "notice_no": f"META-{index:03d}",
                    "notice_ord": "000",
                    "notice_name": f"Metadata notice {index}",
                    "org_name": "Sample City Office",
                    "region": "Gyeonggi",
                    "work_type": "Landscape construction",
                    "base_amount": float(base_amount),
                    "open_datetime": f"2026-03-{index + 1:02d} 09:00:00",
                    "est_price": float(est_price),
                    "lower_rate": 89.745,
                },
            )


class BuildRunMetadataSmokeTests(unittest.TestCase):
    def test_run_build_persists_completed_run_metadata(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "build.db"

            openg_item = {
                "bidNtceNo": "BUILD-001",
                "bidNtceOrd": "000",
                "bidNtceNm": "Build metadata notice",
                "ntceInsttNm": "Sample City Office",
                "opengDt": "2026-03-01 10:00:00",
                "prtcptCnum": "5",
                "opengCorpInfo": "corp^1^owner^90000000",
                "progrsDivCdNm": "opening",
            }
            prepar_item = {
                "bidNtceNo": "BUILD-001",
                "bidNtceOrd": "000",
                "bidNtceNm": "Build metadata notice",
                "ntceInsttNm": "Sample City Office",
                "bssamt": "100000000",
                "rlOpengDt": "2026-03-01 10:00:00",
                "plnprc": "95000000",
                "bidClsfcNo": "0",
                "rbidNo": "000",
                "compnoRsrvtnPrceSno": "1",
                "bsisPlnprc": "95100000",
                "drwtYn": "Y",
                "drwtNum": "2",
            }
            award_item = {
                "bidNtceNo": "BUILD-001",
                "bidNtceOrd": "000",
                "bidNtceNm": "Build metadata notice",
                "dminsttNm": "Sample City Office",
                "rlOpengDt": "2026-03-01 10:00:00",
                "sucsfbidAmt": "91000000",
                "prtcptCnum": "5",
            }

            with (
                patch.object(ingest, "fetch_openg_result_list", return_value=iter([openg_item])),
                patch.object(ingest, "fetch_reserve_price_detail_by_notice", return_value=iter([prepar_item])),
                patch.object(ingest, "fetch_award_list", return_value=iter([award_item])),
            ):
                ingest.run_build(
                    start=date(2026, 3, 1),
                    end=date(2026, 3, 1),
                    enrich_notices=False,
                    chunk_days=7,
                    db_path=str(db_path),
                    filter_regions=[],
                )

            with db_session(str(db_path)) as conn:
                run = get_latest_build_run(conn)

            self.assertIsNotNone(run)
            assert run is not None
            self.assertEqual(run["status"], "completed")
            self.assertEqual(run["opening_rows"], 1)
            self.assertEqual(run["reserve_price_rows"], 1)
            self.assertEqual(run["award_rows"], 1)
            self.assertEqual(run["notice_rows"], 0)
            self.assertEqual(run["total_tenders_after"], 1)
            self.assertEqual(run["total_reserve_prices_after"], 1)
            self.assertEqual(run["filter_regions"], [])


class TrainRunMetadataSmokeTests(unittest.TestCase):
    def test_run_train_persists_completed_run_metadata(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "train.db"
            model_path = tmp_path / "model.pkl"
            _seed_training_rows(db_path)

            with (
                patch.object(train, "N_ESTIMATORS", 5),
                patch.object(train, "MAX_DEPTH", 2),
                patch.object(train, "MIN_SAMPLES_LEAF", 1),
                patch.object(train, "LEARNING_RATE", 0.1),
                patch.object(train, "SUBSAMPLE", 1.0),
            ):
                bundle = train.run_train(
                    db_path=str(db_path),
                    model_path=str(model_path),
                    filter_regions=["Gyeonggi"],
                    filter_work_types=["Landscape construction"],
                )

            self.assertIsNotNone(bundle)
            with db_session(str(db_path)) as conn:
                run = get_latest_train_run(conn)

            self.assertIsNotNone(run)
            assert run is not None
            self.assertEqual(run["status"], "completed")
            self.assertEqual(run["raw_training_rows"], 12)
            self.assertEqual(run["prepared_rows"], 12)
            self.assertGreater(run["n_train"], 0)
            self.assertGreaterEqual(run["n_test"], 0)
            self.assertEqual(run["filter_regions"], ["Gyeonggi"])
            self.assertEqual(run["filter_work_types"], ["Landscape construction"])
            self.assertTrue(model_path.exists())

    def test_run_train_persists_failed_metadata_when_no_rows_exist(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "empty.db"
            model_path = tmp_path / "model.pkl"

            result = train.run_train(
                db_path=str(db_path),
                model_path=str(model_path),
            )

            self.assertIsNone(result)
            with db_session(str(db_path)) as conn:
                run = get_latest_train_run(conn)

            self.assertIsNotNone(run)
            assert run is not None
            self.assertEqual(run["status"], "failed")
            self.assertEqual(run["raw_training_rows"], 0)
            self.assertIn("No training records", run["error_message"])

    def test_list_run_histories_return_newest_first(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "history.db"
            init_db(str(db_path))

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
                        "opening_rows": 1,
                    },
                )
                latest_build_id = create_build_run(
                    conn,
                    {
                        "started_at": "2026-03-02T00:00:00+00:00",
                        "completed_at": "2026-03-02T00:10:00+00:00",
                        "status": "failed",
                        "db_path": str(db_path),
                        "start_date": "2026-03-02",
                        "end_date": "2026-03-02",
                        "filter_regions": [],
                        "error_message": "sample failure",
                    },
                )
                create_train_run(
                    conn,
                    {
                        "started_at": "2026-03-01T01:00:00+00:00",
                        "completed_at": "2026-03-01T01:05:00+00:00",
                        "status": "completed",
                        "db_path": str(db_path),
                        "model_path": str(tmp_path / "model-a.pkl"),
                        "filter_regions": ["Gyeonggi"],
                        "filter_work_types": ["Landscape construction"],
                        "raw_training_rows": 12,
                    },
                )
                latest_train_id = create_train_run(
                    conn,
                    {
                        "started_at": "2026-03-02T01:00:00+00:00",
                        "completed_at": "2026-03-02T01:05:00+00:00",
                        "status": "failed",
                        "db_path": str(db_path),
                        "model_path": str(tmp_path / "model-b.pkl"),
                        "filter_regions": [],
                        "filter_work_types": [],
                        "error_message": "sample training failure",
                    },
                )

                build_runs = list_build_runs(conn, limit=5)
                train_runs = list_train_runs(conn, limit=5)

            self.assertEqual(build_runs[0]["id"], latest_build_id)
            self.assertEqual(build_runs[0]["status"], "failed")
            self.assertEqual(build_runs[1]["filter_regions"], ["Gyeonggi"])
            self.assertEqual(train_runs[0]["id"], latest_train_id)
            self.assertEqual(train_runs[0]["status"], "failed")
            self.assertEqual(train_runs[1]["filter_work_types"], ["Landscape construction"])


if __name__ == "__main__":
    unittest.main()
