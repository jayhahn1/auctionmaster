"""
features.py
===========
피처 엔지니어링 – train.py 와 recommend.py 에서 공통 사용.

목표변수:
    P_ratio = est_price / base_amount   (예정가격 / 기초금액)
    → 이 비율을 분위수 회귀로 예측

피처 목록:
    [범주형]  org_name, region, work_type
    [수치형]  log_base_amount, open_month, open_dow, notice_name_len

범주형 인코딩:
    학습 시: LabelEncoder.fit_transform  (encoders dict 생성)
    추론 시: 학습에 없던 클래스 → -1  (unknown)
"""

import logging
import math
from typing import Optional

import numpy as np
import pandas as pd
from sklearn.preprocessing import LabelEncoder

logger = logging.getLogger(__name__)

# 피처 컬럼 정의
CATEGORICAL_FEATURES: list[str] = ["org_name", "region", "work_type"]
NUMERIC_FEATURES: list[str]     = [
    "log_base_amount",
    "open_month",
    "open_dow",
    "notice_name_len",
]
ALL_FEATURES: list[str] = CATEGORICAL_FEATURES + NUMERIC_FEATURES

# 유효 P_ratio 범위 (이상치 제거용)
P_RATIO_MIN: float = 0.60
P_RATIO_MAX: float = 1.10

# 지역 매핑 (org_name 또는 region 문자열 앞부분으로 지역 추출)
_REGION_PREFIXES: list[str] = [
    "서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종",
    "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남",
    "제주", "조달청",
]


def infer_region(text: Optional[str]) -> Optional[str]:
    """
    기관명/지역명 문자열에서 광역자치단체명을 추출합니다.
    예: "경기도 수원시 팔달구청" → "경기"
    """
    if not text:
        return None
    for prefix in _REGION_PREFIXES:
        if prefix in text:
            return prefix
    return None


def prepare_features(df: pd.DataFrame, for_training: bool = True) -> pd.DataFrame:
    """
    원시 데이터프레임에 피처를 추가하고 필터링합니다.

    Parameters
    ----------
    df           : 원시 레코드 (tenders 테이블 컬럼 필요)
    for_training : True이면 P_ratio 계산 + 이상치 제거

    Returns
    -------
    피처가 추가된 DataFrame (원본 변경 없음)
    """
    df = df.copy()

    # ── 목표변수 (학습용) ──────────────────────────────────────────────────────
    if for_training:
        df["P_ratio"] = df["est_price"] / df["base_amount"]
        before = len(df)
        df = df[
            df["P_ratio"].between(P_RATIO_MIN, P_RATIO_MAX) &
            df["P_ratio"].notna()
        ].copy()
        removed = before - len(df)
        if removed:
            logger.info("P_ratio 이상치 제거: %d건 (%.1f%%)", removed, removed / before * 100)

    # ── 날짜 피처 ──────────────────────────────────────────────────────────────
    df["_dt"] = pd.to_datetime(df["open_datetime"], errors="coerce")
    df["open_month"] = df["_dt"].dt.month.fillna(0).astype(int)
    df["open_dow"]   = df["_dt"].dt.dayofweek.fillna(0).astype(int)  # 0=월요일

    # ── 수치 피처 ──────────────────────────────────────────────────────────────
    # log(1 + base_amount)로 스케일 정규화
    df["log_base_amount"] = np.log1p(
        pd.to_numeric(df["base_amount"], errors="coerce").clip(lower=0).fillna(0)
    )

    # 공고명 길이 (텍스트 복잡도 proxy)
    df["notice_name_len"] = df["notice_name"].fillna("").apply(len)

    # ── 범주형 피처 – 결측 채우기 ────────────────────────────────────────────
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
    """
    DataFrame → 2D numpy 수치 행렬로 변환합니다.

    Parameters
    ----------
    df       : prepare_features() 결과
    encoders : {컬럼명: LabelEncoder} 딕셔너리 (누적 갱신됨)
    fit      : True이면 학습 데이터로 인코더를 fit 합니다

    Returns
    -------
    shape = (n_samples, n_features)  float64
    """
    parts: list[np.ndarray] = []

    # 범주형 → Label Encoding (미지 클래스 → -1)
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

    # 수치형
    for col in NUMERIC_FEATURES:
        col_vals = df[col].fillna(0.0).astype(float).values
        parts.append(col_vals.reshape(-1, 1))

    return np.hstack(parts)
