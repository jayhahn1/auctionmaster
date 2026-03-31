"""
train.py
========
?숈뒿 ?뚯씠?꾨씪??

?뚭퀬由ъ쬁:
  scikit-learn GradientBoostingRegressor (loss="quantile")瑜?
  遺꾩쐞?섎퀎(0.2 / 0.5 / 0.8)濡?媛곴컖 ?숈뒿?⑸땲??

異쒕젰:
  g2b_model.pkl ???ㅼ쓬 ?댁슜???ы븿?섎뒗 踰덈뱾 dict:
    models          : dict[float, GradientBoostingRegressor]
    encoders        : dict[str, LabelEncoder]
    feature_names   : list[str]
    quantiles       : list[float]
    safety_margin   : float  (?숈뒿 ?붿감 Q{SAFETY_MARGIN_QUANTILE} 遺꾩쐞??
    train_stats     : dict   (?숈뒿/?뚯뒪?????ш린, MAE, RMSE ??
    train_date      : str    (UTC ISO timestamp)

?됯?:
  ?쒓컙 ?쒖쑝濡?70/30 遺꾪븷?섏뿬 ?뚯뒪??MAE쨌RMSE 諛?
  紐⑥쓽 臾댄슚?ъ같瑜??섑븳誘몃떖쨌?덇?珥덇낵)??異쒕젰?⑸땲??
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

from auctionmaster.config import (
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
from auctionmaster.db import db_session, fetch_training_data
from auctionmaster.features import (
    ALL_FEATURES,
    CATEGORICAL_FEATURES,
    NUMERIC_FEATURES,
    build_feature_matrix,
    prepare_features,
)

logger = logging.getLogger(__name__)


# ??? ?좏떥 ?????????????????????????????????????????????????????????????????????

def _mae(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.mean(np.abs(y_true - y_pred)))


def _rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))


# ??? ?듭떖 ?숈뒿 ?⑥닔 ???????????????????????????????????????????????????????????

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
    DB?먯꽌 ?곗씠?곕? 濡쒕뱶?섍퀬 遺꾩쐞???뚭? 紐⑤뜽???숈뒿?⑸땲??

    Parameters
    ----------
    db_path           : SQLite ?뚯씪 寃쎈줈
    model_path        : ?숈뒿 寃곌낵 ???寃쎈줈 (.pkl)
    test_ratio        : ?쒓컙 ???뚯뒪????鍮꾩쑉 (湲곕낯 30%)
    verbose           : True?대㈃ ?곸꽭 濡쒓렇 異쒕젰
    filter_regions    : 吏???ㅼ썙??紐⑸줉 (?? ["寃쎄린"]).
                        None ?대㈃ config.DEFAULT_FILTER_REGIONS ?ъ슜.
                        鍮?由ъ뒪??[] ?대㈃ ?꾩껜 ?숈뒿.
    filter_work_types : 怨듭쥌紐??ㅼ썙??紐⑸줉 (?? ["議곌꼍?쒖꽕臾쇱꽕移섍났?ъ뾽"]).
                        None ?대㈃ config.DEFAULT_FILTER_WORK_TYPES ?ъ슜.
                        鍮?由ъ뒪??[] ?대㈃ ?꾩껜 ?숈뒿.
    date_start        : 媛쒖같?쇱떆 ?섑븳 (?? "2023-01-01").  None = ?쒗븳 ?놁쓬.
    date_end          : 媛쒖같?쇱떆 ?곹븳 (?? "2023-01-31").  None = ?쒗븳 ?놁쓬.

    Returns
    -------
    ??λ맂 bundle dict (?ㅻ쪟 ??None)
    """
    # None ??config 湲곕낯媛??곸슜
    if filter_regions is None:
        filter_regions = DEFAULT_FILTER_REGIONS or []
    if filter_work_types is None:
        filter_work_types = DEFAULT_FILTER_WORK_TYPES or []

    if filter_regions:
        logger.info("吏???꾪꽣: %s", filter_regions)
    if filter_work_types:
        logger.info("怨듭쥌 ?꾪꽣: %s", filter_work_types)
    if date_start or date_end:
        logger.info("?좎쭨 ?꾪꽣: %s ~ %s", date_start or "-", date_end or "-")

    # ?? 1. ?곗씠??濡쒕뱶 ????????????????????????????????????????????????????????
    with db_session(db_path) as conn:
        records = fetch_training_data(
            conn,
            filter_regions=filter_regions or None,
            filter_work_types=filter_work_types or None,
            date_start=date_start,
            date_end=date_end,
        )

    if not records:
        logger.error("?숈뒿 ?곗씠?곌? ?놁뒿?덈떎. 癒쇱? 'build' 紐낅졊???ㅽ뻾?섏꽭??")
        return None

    df_raw = pd.DataFrame(records)
    logger.info("Loaded %d raw training records", len(df_raw))

    # ?? 2. ?쇱쿂 ?앹꽦 ??????????????????????????????????????????????????????????
    df = prepare_features(df_raw, for_training=True)
    logger.info("?쇱쿂 ?앹꽦 ?? %d嫄? P_ratio: [%.4f, %.4f]",
                len(df), df["P_ratio"].min(), df["P_ratio"].max())

    if len(df) < 30:
        logger.warning("?숈뒿 ?곗씠?곌? 留ㅼ슦 ?곸뒿?덈떎 (%d嫄?. 紐⑤뜽 ?좊ː?꾧? ??쓣 ???덉뒿?덈떎.", len(df))

    # ?? 3. ?쒓컙 ??Train / Test 遺꾪븷 ?????????????????????????????????????????
    df_sorted  = df.sort_values("_dt", na_position="first").reset_index(drop=True)
    split_idx  = max(int(len(df_sorted) * (1 - test_ratio)), 1)
    df_train   = df_sorted.iloc[:split_idx].copy()
    df_test    = df_sorted.iloc[split_idx:].copy()

    logger.info("Train=%d  Test=%d", len(df_train), len(df_test))

    # ?? 4. ?쇱쿂 ?됰젹 ??????????????????????????????????????????????????????????
    encoders: dict[str, LabelEncoder] = {}
    X_train = build_feature_matrix(df_train, encoders, fit=True)
    y_train = df_train["P_ratio"].values

    X_test  = build_feature_matrix(df_test, encoders, fit=False)
    y_test  = df_test["P_ratio"].values

    logger.info("?쇱쿂 ?됰젹: X_train %s  X_test %s", X_train.shape, X_test.shape)

    # ?? 5. 遺꾩쐞?섎퀎 ?숈뒿 ??????????????????????????????????????????????????????
    models: dict[float, GradientBoostingRegressor] = {}

    for q in QUANTILES:
        logger.info("Training quantile=%.2f", q)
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
        logger.info("  quantile=%.2f ?꾨즺", q)

    # ?? 6. ?덉쟾留덉쭊 怨꾩궛 (?숈뒿 ???붿감 湲곕컲) ?????????????????????????????????
    median_q = 0.5 if 0.5 in QUANTILES else QUANTILES[len(QUANTILES) // 2]
    y_hat_train = models[median_q].predict(X_train)
    residuals   = y_train - y_hat_train          # ?묒닔 = 怨쇱냼異붿젙
    safety_margin = float(np.quantile(residuals, SAFETY_MARGIN_QUANTILE))

    logger.info(
        "?덉쟾留덉쭊 (?붿감 Q%.2f): %+.6f  "
        "(?곸슜 ??P_hat_adj = P_hat + %.6f)",
        SAFETY_MARGIN_QUANTILE, safety_margin, safety_margin,
    )

    # ?? 7. ?뚯뒪?????됯? ?????????????????????????????????????????????????????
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

        logger.info("?뚯뒪???됯?: MAE=%.5f  RMSE=%.5f", mae, rmse)

        # 紐⑥쓽 ?ъ같 ?쒕??덉씠??(adjusted P_hat?쇰줈 ?섑븳???ъ같?덉쓣 ??
        base_amounts   = df_test["base_amount"].values
        true_est       = df_test["est_price"].values
        p_hat_adj      = (y_hat_test + safety_margin) * base_amounts
        bid_simulation = DEFAULT_LOWER_RATE * p_hat_adj + 1  # ?섑븳 + 1??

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
            "紐⑥쓽 ?ъ같(?섑븳+1??: ?좏슚=%.1f%%  ?섑븳誘몃떖=%.2f%%  ?덇?珥덇낵=%.2f%%",
            valid_rate * 100, inv_below * 100, inv_above * 100,
        )

        if verbose:
            # 遺꾩쐞?섎퀎 ?뚯뒪??而ㅻ쾭由ъ?
            for q, model in sorted(models.items()):
                y_q = model.predict(X_test)
                coverage = float(np.mean(y_test <= y_q))
                logger.info("  Q%.2f 而ㅻ쾭由ъ?: %.2f%% (?댁긽?? %.0f%%)",
                            q, coverage * 100, q * 100)

    # ?? 8. 紐⑤뜽 踰덈뱾 ????????????????????????????????????????????????????????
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
        # ?숈뒿???곸슜???꾪꽣 (?ы쁽??異붿쟻)
        "filter_regions":      filter_regions,
        "filter_work_types":   filter_work_types,
        # ?좎쭨 踰붿쐞 ?꾪꽣 (?ы쁽??異붿쟻)
        "date_start":          date_start,
        "date_end":            date_end,
    }

    out_path = Path(model_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with out_path.open("wb") as f:
        pickle.dump(bundle, f, protocol=pickle.HIGHEST_PROTOCOL)

    logger.info("紐⑤뜽 ????꾨즺: %s", model_path)
    return bundle

