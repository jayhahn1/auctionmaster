"""Central configuration for AuctionMaster."""

from __future__ import annotations

import os
from pathlib import Path

from auctionmaster.env import find_dotenv, load_dotenv


ENV_PATH = load_dotenv()
REPO_ROOT = Path(__file__).resolve().parents[1]


def _get_env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _normalize_api_key(value: str) -> str:
    normalized = value.strip()
    placeholders = {
        "",
        "replace-with-your-api-key",
        "your-api-key",
        "changeme",
    }
    return "" if normalized.lower() in placeholders else normalized


API_KEY: str = _normalize_api_key(_get_env("G2B_API_KEY"))


def require_api_key() -> str:
    """Return the configured G2B API key or raise a helpful error."""
    if API_KEY:
        return API_KEY
    env_hint = find_dotenv() or (REPO_ROOT / ".env")
    raise RuntimeError(
        "G2B_API_KEY is not set. Copy .env.example to .env, set your API key, "
        f"and try again. Expected env file: {env_hint}"
    )


BID_NOTICE_BASE_URL: str = _get_env(
    "G2B_BID_NOTICE_URL",
    "http://apis.data.go.kr/1230000/ad/BidPublicInfoService",
)
BID_RESULT_BASE_URL: str = _get_env(
    "G2B_BID_RESULT_URL",
    "http://apis.data.go.kr/1230000/as/ScsbidInfoService",
)


OP_BID_CNSTWK = "getBidPblancListInfoCnstwk"
OP_BID_BASIS_CNSTWK = "getBidPblancListInfoCnstwkBsisAmount"
OP_AWARD_CNSTWK = "getScsbidListSttusCnstwk"
OP_OPENG_CNSTWK = "getOpengResultListInfoCnstwk"
OP_PREPAR_CNSTWK = "getOpengResultListInfoCnstwkPreparPcDetail"


DB_PATH: str = _get_env("G2B_DB_PATH", "g2b_data.db")
MODEL_PATH: str = _get_env("G2B_MODEL_PATH", "g2b_model.pkl")


QUANTILES: list[float] = [0.2, 0.5, 0.8]
N_ESTIMATORS: int = 300
MAX_DEPTH: int = 4
LEARNING_RATE: float = 0.05
SUBSAMPLE: float = 0.8
MIN_SAMPLES_LEAF: int = 10
SAFETY_MARGIN_QUANTILE: float = 0.85


DEFAULT_LOWER_RATE: float = float(_get_env("G2B_LOWER_RATE", "0.89745"))
DEFAULT_TICK_UNIT: int = int(_get_env("G2B_TICK_UNIT", "1"))
TARGET_INVALID_PROB: float = float(_get_env("G2B_TARGET_INVALID_PROB", "0.01"))
MONTE_CARLO_SAMPLES: int = int(_get_env("G2B_MC_SAMPLES", "10000"))


DEFAULT_FILTER_REGIONS: list[str] = []
DEFAULT_FILTER_WORK_TYPES: list[str] = []


PAGE_SIZE: int = 100
MAX_RETRIES: int = 5
RETRY_BACKOFF_BASE: float = 2.0
REQUEST_TIMEOUT: int = 30
RATE_LIMIT_DELAY: float = 0.35
