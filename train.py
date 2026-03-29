"""
train.py
========
학습 파이프라인.

알고리즘:
  scikit-learn GradientBoostingRegressor (loss="quantile")를
  분위수별(0.2 / 0.5 / 0.8)로 각각 학습합니다.

출력:
  g2b_model.pkl – 다음 내용을 포함하는 번들 dict:
    models          : dict[float, GradientBoostingRegressor]
    encoders        : dict[str, LabelEncoder]
    feature_names   : list[str]
    quantiles       : list[float]
    safety_margin   : float  (학습 잔차 Q{SAFETY_MARGIN_QUANTILE} 분위수)
    train_stats     : dict   (학습/테스트 셋 크기, MAE, RMSE 등)
    train_date      : str    (UTC ISO timestamp)

평가:
  시간 순으로 70/30 분할하여 테스트 MAE·RMSE 및
  모의 무효투찰률(하한미달·예가초과)을 출력합니다.
"""

import logging
import pickle
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.preprocessing import LabelEncoder

from config import (
    DB_PATH,
    DEFAULT_FILTER_REGIONS,
    DEFAULT_FILTER_WORK_TYPES,
    DEFAULT_LOWER_RATE,
    LEARNING_RATE,
    MAX_DEPTH,
    MIN_SAMPLES_LEAF,
    MODEL_PATH,
    N_ESTIMATORS,
    QUANTILES,
    SAFETY_MARGIN_QUANTILE,
    SUBSAMPLE,
)
from db import db_session, fetch_training_data
from features import (
    ALL_FEATURES,
    CATEGORICAL_FEATURES,
    NUMERIC_FEATURES,
    build_feature_matrix,
    prepare_features,
)

logger = logging.getLogger(__name__)


# ─── 유틸 ─────────────────────────────────────────────────────────────────────

def _mae(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.mean(np.abs(y_true - y_pred)))


def _rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))


# ─── 핵심 학습 함수 ───────────────────────────────────────────────────────────

def run_train(
    db_path: str = DB_PATH,
    model_path: str = MODEL_PATH,
    test_ratio: float = 0.30,
    verbose: bool = True,
    filter_regions: Optional[list] = None,
    filter_work_types: Optional[list] = None,
    date_start: Optional[str] = None,
    date_end: Optional[str] = None,
) -> Optional[dict]:
    """
    DB에서 데이터를 로드하고 분위수 회귀 모델을 학습합니다.

    Parameters
    ----------
    db_path           : SQLite 파일 경로
    model_path        : 학습 결과 저장 경로 (.pkl)
    test_ratio        : 시간 순 테스트 셋 비율 (기본 30%)
    verbose           : True이면 상세 로그 출력
    filter_regions    : 지역 키워드 목록 (예: ["경기"]).
                        None 이면 config.DEFAULT_FILTER_REGIONS 사용.
                        빈 리스트 [] 이면 전체 학습.
    filter_work_types : 공종명 키워드 목록 (예: ["조경시설물설치공사업"]).
                        None 이면 config.DEFAULT_FILTER_WORK_TYPES 사용.
                        빈 리스트 [] 이면 전체 학습.
    date_start        : 개찰일시 하한 (예: "2023-01-01").  None = 제한 없음.
    date_end          : 개찰일시 상한 (예: "2023-01-31").  None = 제한 없음.

    Returns
    -------
    저장된 bundle dict (오류 시 None)
    """
    # None → config 기본값 적용
    if filter_regions is None:
        filter_regions = DEFAULT_FILTER_REGIONS or []
    if filter_work_types is None:
        filter_work_types = DEFAULT_FILTER_WORK_TYPES or []

    if filter_regions:
        logger.info("지역 필터: %s", filter_regions)
    if filter_work_types:
        logger.info("공종 필터: %s", filter_work_types)
    if date_start or date_end:
        logger.info("날짜 필터: %s ~ %s", date_start or "-", date_end or "-")

    # ── 1. 데이터 로드 ────────────────────────────────────────────────────────
    with db_session(db_path) as conn:
        records = fetch_training_data(
            conn,
            filter_regions=filter_regions or None,
            filter_work_types=filter_work_types or None,
            date_start=date_start,
            date_end=date_end,
        )

    if not records:
        logger.error("학습 데이터가 없습니다. 먼저 'build' 명령을 실행하세요.")
        return None

    df_raw = pd.DataFrame(records)
    logger.info("원시 레코드: %d건", len(df_raw))

    # ── 2. 피처 생성 ──────────────────────────────────────────────────────────
    df = prepare_features(df_raw, for_training=True)
    logger.info("피처 생성 후: %d건  P_ratio: [%.4f, %.4f]",
                len(df), df["P_ratio"].min(), df["P_ratio"].max())

    if len(df) < 30:
        logger.warning("학습 데이터가 매우 적습니다 (%d건). 모델 신뢰도가 낮을 수 있습니다.", len(df))

    # ── 3. 시간 순 Train / Test 분할 ─────────────────────────────────────────
    df_sorted  = df.sort_values("_dt", na_position="first").reset_index(drop=True)
    split_idx  = max(int(len(df_sorted) * (1 - test_ratio)), 1)
    df_train   = df_sorted.iloc[:split_idx].copy()
    df_test    = df_sorted.iloc[split_idx:].copy()

    logger.info("Train=%d  Test=%d", len(df_train), len(df_test))

    # ── 4. 피처 행렬 ──────────────────────────────────────────────────────────
    encoders: dict[str, LabelEncoder] = {}
    X_train = build_feature_matrix(df_train, encoders, fit=True)
    y_train = df_train["P_ratio"].values

    X_test  = build_feature_matrix(df_test, encoders, fit=False)
    y_test  = df_test["P_ratio"].values

    logger.info("피처 행렬: X_train %s  X_test %s", X_train.shape, X_test.shape)

    # ── 5. 분위수별 학습 ──────────────────────────────────────────────────────
    models: dict[float, GradientBoostingRegressor] = {}

    for q in QUANTILES:
        logger.info("학습 중: quantile=%.2f …", q)
        gbr = GradientBoostingRegressor(
            loss="quantile",
            alpha=q,
            n_estimators=N_ESTIMATORS,
            max_depth=MAX_DEPTH,
            learning_rate=LEARNING_RATE,
            subsample=SUBSAMPLE,
            min_samples_leaf=MIN_SAMPLES_LEAF,
            random_state=42,
            verbose=0,
        )
        gbr.fit(X_train, y_train)
        models[q] = gbr
        logger.info("  quantile=%.2f 완료", q)

    # ── 6. 안전마진 계산 (학습 셋 잔차 기반) ─────────────────────────────────
    median_q = 0.5 if 0.5 in QUANTILES else QUANTILES[len(QUANTILES) // 2]
    y_hat_train = models[median_q].predict(X_train)
    residuals   = y_train - y_hat_train          # 양수 = 과소추정
    safety_margin = float(np.quantile(residuals, SAFETY_MARGIN_QUANTILE))

    logger.info(
        "안전마진 (잔차 Q%.2f): %+.6f  "
        "(적용 시 P_hat_adj = P_hat + %.6f)",
        SAFETY_MARGIN_QUANTILE, safety_margin, safety_margin,
    )

    # ── 7. 테스트 셋 평가 ─────────────────────────────────────────────────────
    train_stats: dict = {
        "n_train": len(df_train),
        "n_test":  len(df_test),
        "quantiles": QUANTILES,
        "safety_margin": safety_margin,
    }

    if len(y_test) > 0:
        y_hat_test = models[median_q].predict(X_test)
        mae  = _mae(y_test, y_hat_test)
        rmse = _rmse(y_test, y_hat_test)
        train_stats["test_mae"]  = mae
        train_stats["test_rmse"] = rmse

        logger.info("테스트 평가: MAE=%.5f  RMSE=%.5f", mae, rmse)

        # 모의 투찰 시뮬레이션 (adjusted P_hat으로 하한에 투찰했을 때)
        base_amounts   = df_test["base_amount"].values
        true_est       = df_test["est_price"].values
        p_hat_adj      = (y_hat_test + safety_margin) * base_amounts
        bid_simulation = DEFAULT_LOWER_RATE * p_hat_adj + 1  # 하한 + 1원

        lower_limits   = DEFAULT_LOWER_RATE * true_est
        n              = len(true_est)

        inv_below = float(np.sum(bid_simulation < lower_limits)      / n)
        inv_above = float(np.sum(bid_simulation > true_est)          / n)
        valid_rate = 1.0 - inv_below - inv_above

        train_stats.update({
            "sim_inv_below": inv_below,
            "sim_inv_above": inv_above,
            "sim_valid_rate": valid_rate,
        })

        logger.info(
            "모의 투찰(하한+1원): 유효=%.1f%%  하한미달=%.2f%%  예가초과=%.2f%%",
            valid_rate * 100, inv_below * 100, inv_above * 100,
        )

        if verbose:
            # 분위수별 테스트 커버리지
            for q, model in sorted(models.items()):
                y_q = model.predict(X_test)
                coverage = float(np.mean(y_test <= y_q))
                logger.info("  Q%.2f 커버리지: %.2f%% (이상적: %.0f%%)",
                            q, coverage * 100, q * 100)

    # ── 8. 모델 번들 저장 ─────────────────────────────────────────────────────
    bundle = {
        "models":              models,
        "encoders":            encoders,
        "feature_names":       ALL_FEATURES,
        "categorical_features":CATEGORICAL_FEATURES,
        "numeric_features":    NUMERIC_FEATURES,
        "quantiles":           QUANTILES,
        "safety_margin":       safety_margin,
        "train_stats":         train_stats,
        "train_date":          datetime.now(timezone.utc).isoformat(),
        # 학습에 적용된 필터 (재현성 추적)
        "filter_regions":      filter_regions,
        "filter_work_types":   filter_work_types,
        # 날짜 범위 필터 (재현성 추적)
        "date_start":          date_start,
        "date_end":            date_end,
    }

    out_path = Path(model_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with out_path.open("wb") as f:
        pickle.dump(bundle, f, protocol=pickle.HIGHEST_PROTOCOL)

    logger.info("모델 저장 완료: %s", model_path)
    return bundle
