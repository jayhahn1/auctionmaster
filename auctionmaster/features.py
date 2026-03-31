"""
features.py
===========
Shared feature engineering helpers used by training and recommendation.
"""

import logging
from typing import Optional

import numpy as np
import pandas as pd
from sklearn.preprocessing import LabelEncoder

logger = logging.getLogger(__name__)


CATEGORICAL_FEATURES: list[str] = ["org_name", "region", "work_type"]
NUMERIC_FEATURES: list[str] = [
    "log_base_amount",
    "open_month",
    "open_dow",
    "notice_name_len",
]
ALL_FEATURES: list[str] = CATEGORICAL_FEATURES + NUMERIC_FEATURES

P_RATIO_MIN: float = 0.60
P_RATIO_MAX: float = 1.10

_REGION_PREFIXES: list[str] = [
    "서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종",
    "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남",
    "제주", "조달청",
]


def infer_region(text: Optional[str]) -> Optional[str]:
    """Infer the broad region from a notice or organization string."""
    if not text:
        return None
    for prefix in _REGION_PREFIXES:
        if prefix in text:
            return prefix
    return None


def prepare_features(df: pd.DataFrame, for_training: bool = True) -> pd.DataFrame:
    """Add derived features and sanitize inputs."""
    df = df.copy()

    if for_training:
        df["P_ratio"] = df["est_price"] / df["base_amount"]
        before = len(df)
        df = df[
            df["P_ratio"].between(P_RATIO_MIN, P_RATIO_MAX) &
            df["P_ratio"].notna()
        ].copy()
        removed = before - len(df)
        if removed:
            logger.info("Removed %d out-of-range P_ratio rows", removed)

    df["_dt"] = pd.to_datetime(df["open_datetime"], errors="coerce")
    df["open_month"] = df["_dt"].dt.month.fillna(0).astype(int)
    df["open_dow"] = df["_dt"].dt.dayofweek.fillna(0).astype(int)

    df["log_base_amount"] = np.log1p(
        pd.to_numeric(df["base_amount"], errors="coerce").clip(lower=0).fillna(0)
    )
    df["notice_name_len"] = df["notice_name"].fillna("").apply(len)

    df["region"] = df["region"].fillna("").apply(
        lambda x: infer_region(x) if not x else x
    ).replace("", "__UNKNOWN__")

    for col in CATEGORICAL_FEATURES:
        df[col] = df[col].fillna("__UNKNOWN__").astype(str).str.strip()
        df[col] = df[col].replace("", "__UNKNOWN__")

    return df


def build_feature_matrix(
    df: pd.DataFrame,
    encoders: dict[str, LabelEncoder],
    fit: bool = False,
) -> np.ndarray:
    """Convert a prepared dataframe into a numeric model matrix."""
    parts: list[np.ndarray] = []

    for col in CATEGORICAL_FEATURES:
        vals = df[col].fillna("__UNKNOWN__").astype(str).values
        if fit or col not in encoders:
            le = LabelEncoder()
            le.fit(vals)
            encoders[col] = le

        le = encoders[col]
        known = set(le.classes_)
        encoded = np.array(
            [le.transform([v])[0] if v in known else -1 for v in vals],
            dtype=float,
        )
        parts.append(encoded.reshape(-1, 1))

    for col in NUMERIC_FEATURES:
        col_vals = df[col].fillna(0.0).astype(float).values
        parts.append(col_vals.reshape(-1, 1))

    return np.hstack(parts)
