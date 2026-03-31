"""Shared feature engineering helpers used by training and recommendation."""

from __future__ import annotations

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

_REGION_ALIASES: list[tuple[str, tuple[str, ...]]] = [
    ("서울", ("서울특별시", "서울")),
    ("부산", ("부산광역시", "부산")),
    ("대구", ("대구광역시", "대구")),
    ("인천", ("인천광역시", "인천")),
    ("경기", ("경기도", "경기")),
    ("강원", ("강원특별자치도", "강원도", "강원")),
    ("충북", ("충청북도", "충북")),
    ("충남", ("충청남도", "충남")),
    ("전북", ("전북특별자치도", "전라북도", "전북")),
    ("전남", ("전라남도", "전남")),
    ("경북", ("경상북도", "경북")),
    ("경남", ("경상남도", "경남")),
    ("광주", ("광주광역시", "광주광역")),
    ("대전", ("대전광역시", "대전")),
    ("울산", ("울산광역시", "울산")),
    ("세종", ("세종특별자치시", "세종")),
    ("제주", ("제주특별자치도", "제주")),
    ("조달청", ("조달청",)),
]


def infer_region(text: Optional[str]) -> Optional[str]:
    """Infer a broad region label from a notice or organization string."""
    if not text:
        return None
    for region, aliases in _REGION_ALIASES:
        if any(alias in text for alias in aliases):
            return region
    return None


def _resolve_region(row: pd.Series) -> str:
    """Resolve region using explicit value first, then fall back to text inference."""
    raw_region = str(row.get("region", "") or "").strip()
    if raw_region:
        return raw_region

    for field in ("org_name", "notice_name"):
        inferred = infer_region(str(row.get(field, "") or "").strip())
        if inferred:
            return inferred

    return "__UNKNOWN__"


def prepare_features(df: pd.DataFrame, for_training: bool = True) -> pd.DataFrame:
    """Add derived features and sanitize inputs."""
    df = df.copy()

    if for_training:
        df["P_ratio"] = df["est_price"] / df["base_amount"]
        before = len(df)
        df = df[
            df["P_ratio"].between(P_RATIO_MIN, P_RATIO_MAX)
            & df["P_ratio"].notna()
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

    df["region"] = df.apply(_resolve_region, axis=1)

    for column in CATEGORICAL_FEATURES:
        df[column] = df[column].fillna("__UNKNOWN__").astype(str).str.strip()
        df[column] = df[column].replace("", "__UNKNOWN__")

    return df


def build_feature_matrix(
    df: pd.DataFrame,
    encoders: dict[str, LabelEncoder],
    fit: bool = False,
) -> np.ndarray:
    """Convert a prepared dataframe into a numeric model matrix."""
    parts: list[np.ndarray] = []

    for column in CATEGORICAL_FEATURES:
        values = df[column].fillna("__UNKNOWN__").astype(str).values
        if fit or column not in encoders:
            encoder = LabelEncoder()
            encoder.fit(values)
            encoders[column] = encoder

        encoder = encoders[column]
        known = set(encoder.classes_)
        encoded = np.array(
            [encoder.transform([value])[0] if value in known else -1 for value in values],
            dtype=float,
        )
        parts.append(encoded.reshape(-1, 1))

    for column in NUMERIC_FEATURES:
        column_values = df[column].fillna(0.0).astype(float).values
        parts.append(column_values.reshape(-1, 1))

    return np.hstack(parts)
