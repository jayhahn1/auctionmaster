"""Smoke tests for CLI training output."""

from __future__ import annotations

import argparse
import io
import pickle
import shutil
import unittest
import uuid
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from auctionmaster import cli, train
from auctionmaster.db import db_session, init_db, upsert_tender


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
            base_amount = 100_000_000 + index * 2_000_000
            est_price = base_amount * (0.92 + index * 0.002)
            upsert_tender(
                conn,
                {
                    "notice_no": f"TRAIN-{index:03d}",
                    "notice_ord": "000",
                    "notice_name": f"Sample training notice {index}",
                    "org_name": "Sample City Office",
                    "region": "Gyeonggi",
                    "work_type": "Landscape construction",
                    "base_amount": float(base_amount),
                    "open_datetime": f"2026-03-{index + 1:02d} 09:00:00",
                    "est_price": float(est_price),
                    "lower_rate": 89.745,
                },
            )


class TrainCliSmokeTests(unittest.TestCase):
    def test_cmd_train_writes_model_bundle(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "train.db"
            model_path = tmp_path / "model.pkl"
            _seed_training_rows(db_path)

            args = argparse.Namespace(
                db=str(db_path),
                model=str(model_path),
                filter_region=["Gyeonggi"],
                filter_work_type=["Landscape construction"],
            )
            output = io.StringIO()

            with (
                patch.object(train, "N_ESTIMATORS", 5),
                patch.object(train, "MAX_DEPTH", 2),
                patch.object(train, "MIN_SAMPLES_LEAF", 1),
                patch.object(train, "LEARNING_RATE", 0.1),
                patch.object(train, "SUBSAMPLE", 1.0),
                redirect_stdout(output),
            ):
                exit_code = cli.cmd_train(args)

            self.assertEqual(exit_code, 0)
            self.assertTrue(model_path.exists())
            self.assertIn("Training complete", output.getvalue())

            with model_path.open("rb") as handle:
                bundle = pickle.load(handle)

            self.assertIn("models", bundle)
            self.assertIn("train_stats", bundle)
            self.assertEqual(bundle["filter_regions"], ["Gyeonggi"])
            self.assertEqual(bundle["filter_work_types"], ["Landscape construction"])
            self.assertGreater(bundle["train_stats"]["n_train"], 0)


if __name__ == "__main__":
    unittest.main()
