"""Smoke tests for the refactored AuctionMaster foundation."""

from __future__ import annotations

import argparse
import importlib
import io
import json
import os
import shutil
import unittest
import uuid
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
from sklearn.preprocessing import LabelEncoder


TRACKED_ENV_VARS = [
    "G2B_API_KEY",
    "G2B_DB_PATH",
    "G2B_MODEL_PATH",
    "G2B_LOWER_RATE",
    "G2B_TICK_UNIT",
    "G2B_TARGET_INVALID_PROB",
    "G2B_MC_SAMPLES",
]
TEST_TEMP_ROOT = Path(__file__).resolve().parents[1] / ".tmp_test"


@contextmanager
def sandbox_workdir():
    """Create a writable test directory inside the repository workspace."""
    TEST_TEMP_ROOT.mkdir(exist_ok=True)
    path = TEST_TEMP_ROOT / f"run_{uuid.uuid4().hex}"
    path.mkdir(parents=True, exist_ok=False)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


@contextmanager
def isolated_config(env_text: str):
    """Load `auctionmaster.config` from an isolated working directory."""
    original_cwd = Path.cwd()
    original_values = {key: os.environ.get(key) for key in TRACKED_ENV_VARS}

    with sandbox_workdir() as tmp_path:
        env_path = tmp_path / ".env"
        env_path.write_text(env_text, encoding="utf-8")

        try:
            os.chdir(tmp_path)
            for key in TRACKED_ENV_VARS:
                os.environ.pop(key, None)

            env_module = importlib.import_module("auctionmaster.env")
            config_module = importlib.import_module("auctionmaster.config")
            env_module = importlib.reload(env_module)
            config_module = importlib.reload(config_module)
            yield config_module, env_path
        finally:
            os.chdir(original_cwd)
            for key, value in original_values.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

            importlib.reload(importlib.import_module("auctionmaster.env"))
            importlib.reload(importlib.import_module("auctionmaster.config"))


class ConfigSmokeTests(unittest.TestCase):
    def test_config_loads_values_from_dotenv(self) -> None:
        env_text = "\n".join(
            [
                "G2B_API_KEY=test-api-key",
                "G2B_DB_PATH=test_data.db",
                "G2B_MODEL_PATH=test_model.pkl",
            ]
        )

        with isolated_config(env_text) as (config, env_path):
            self.assertEqual(config.API_KEY, "test-api-key")
            self.assertEqual(config.DB_PATH, "test_data.db")
            self.assertEqual(config.MODEL_PATH, "test_model.pkl")
            self.assertEqual(Path(config.ENV_PATH), env_path)
            self.assertEqual(config.require_api_key(), "test-api-key")

    def test_placeholder_api_key_is_treated_as_missing(self) -> None:
        with isolated_config("G2B_API_KEY=replace-with-your-api-key") as (config, env_path):
            self.assertEqual(config.API_KEY, "")
            self.assertEqual(Path(config.ENV_PATH), env_path)
            with self.assertRaises(RuntimeError):
                config.require_api_key()


class CliSmokeTests(unittest.TestCase):
    def test_doctor_reports_ready_state_with_temp_assets(self) -> None:
        from auctionmaster import cli
        from auctionmaster import config

        with sandbox_workdir() as tmp_path:
            env_path = tmp_path / ".env"
            env_path.write_text("G2B_API_KEY=test-api-key", encoding="utf-8")
            db_path = tmp_path / "test.db"
            model_path = tmp_path / "model.pkl"
            db_path.touch()
            model_path.touch()

            args = argparse.Namespace(db=str(db_path), model=str(model_path))
            buffer = io.StringIO()

            with (
                patch.object(config, "API_KEY", "test-api-key"),
                patch.object(config, "ENV_PATH", str(env_path)),
                redirect_stdout(buffer),
            ):
                exit_code = cli.cmd_doctor(args)

        output = buffer.getvalue()
        self.assertEqual(exit_code, 0)
        self.assertIn("AuctionMaster Doctor", output)
        self.assertIn("G2B_API_KEY", output)
        self.assertIn("streamlit", output)
        self.assertIn(str(db_path), output)


class FakeModel:
    def __init__(self, prediction: float):
        self.prediction = prediction

    def predict(self, matrix: np.ndarray) -> np.ndarray:
        if matrix.shape[0] != 1:
            raise AssertionError("Smoke test expected a single-row prediction matrix.")
        return np.array([self.prediction], dtype=float)


class RecommendationSmokeTests(unittest.TestCase):
    @staticmethod
    def _encoder(*values: str) -> LabelEncoder:
        encoder = LabelEncoder()
        encoder.fit(np.array(values, dtype=str))
        return encoder

    def test_recommend_bid_returns_consistent_payload(self) -> None:
        from auctionmaster import recommend

        bundle = {
            "models": {
                0.2: FakeModel(0.92),
                0.5: FakeModel(0.95),
                0.8: FakeModel(0.98),
            },
            "encoders": {
                "org_name": self._encoder("Sample City Office", "__UNKNOWN__"),
                "region": self._encoder("Gyeonggi", "__UNKNOWN__"),
                "work_type": self._encoder("Landscape construction", "__UNKNOWN__"),
            },
            "safety_margin": 0.005,
        }
        notice = {
            "notice_no": "TEST-001",
            "notice_name": "Regional landscape construction",
            "org_name": "Sample City Office",
            "region": "Gyeonggi",
            "work_type": "Landscape construction",
            "base_amount": 100_000_000,
            "open_datetime": "2026-03-31 09:00:00",
        }

        with (
            patch.object(recommend, "load_model", return_value=bundle),
            patch.object(recommend.logger, "warning"),
        ):
            result = recommend.recommend_bid(
                notice=notice,
                lower_rate=0.85,
                tick=100,
                n_mc_samples=500,
            )

        self.assertLessEqual(result["q20"], result["q50"])
        self.assertLessEqual(result["q50"], result["q80"])
        self.assertGreater(result["bid_recommended"], 0)
        self.assertLessEqual(result["bid_recommended"], result["est_price_hat"])
        self.assertGreaterEqual(result["mc_p_valid"], 0.0)
        self.assertLessEqual(result["mc_p_valid"], 1.0)
        self.assertIn("p_ratio_stats", result)


class FeatureAndSampleSmokeTests(unittest.TestCase):
    def test_prepare_features_infers_korean_region_prefix(self) -> None:
        from auctionmaster.features import prepare_features

        frame = prepare_features(
            pd.DataFrame(
                [
                    {
                        "notice_name": "테스트 공고",
                        "org_name": "경기도 광주시",
                        "region": "",
                        "work_type": "조경식재시설물공사",
                        "base_amount": 100_000_000,
                        "open_datetime": "2026-03-31 09:00:00",
                        "est_price": 95_000_000,
                    }
                ]
            ),
            for_training=True,
        )
        self.assertEqual(frame.iloc[0]["region"], "경기")

    def test_sample_notice_json_is_valid(self) -> None:
        sample_path = Path(__file__).resolve().parents[1] / "sample_notice.json"
        payload = json.loads(sample_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["region"], "경기")
        self.assertGreater(payload["base_amount"], 0)


if __name__ == "__main__":
    unittest.main()
