"""Model training flow for AuctionMaster."""

from __future__ import annotations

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
from auctionmaster.db import (
    create_train_run,
    db_session,
    fetch_training_data,
    init_db,
    update_train_run,
)
from auctionmaster.features import (
    ALL_FEATURES,
    CATEGORICAL_FEATURES,
    NUMERIC_FEATURES,
    build_feature_matrix,
    prepare_features,
)

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _mae(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.mean(np.abs(y_true - y_pred)))


def _rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))


def run_train(
    db_path: str = DB_PATH,
    model_path: str = MODEL_PATH,
    test_ratio: float = 0.30,
    verbose: bool = True,
    filter_regions: Optional[list[str]] = None,
    filter_work_types: Optional[list[str]] = None,
    date_start: Optional[str] = None,
    date_end: Optional[str] = None,
) -> Optional[dict]:
    """
    Train the quantile-regression model bundle from the SQLite database.

    The bundle stores the trained models, fitted encoders, metadata, and
    summary statistics used by the recommendation runtime.
    """
    if filter_regions is None:
        filter_regions = DEFAULT_FILTER_REGIONS or []
    if filter_work_types is None:
        filter_work_types = DEFAULT_FILTER_WORK_TYPES or []

    init_db(db_path)
    train_run_id: int | None = None
    raw_training_rows = 0
    prepared_rows = 0
    train_stats: dict[str, object] = {}
    safety_margin = 0.0

    with db_session(db_path) as conn:
        train_run_id = create_train_run(
            conn,
            {
                "started_at": _utc_now_iso(),
                "status": "running",
                "db_path": db_path,
                "model_path": model_path,
                "test_ratio": test_ratio,
                "filter_regions": filter_regions,
                "filter_work_types": filter_work_types,
                "date_start": date_start,
                "date_end": date_end,
                "quantiles": QUANTILES,
            },
        )

    if filter_regions:
        logger.info("Region filters: %s", filter_regions)
    if filter_work_types:
        logger.info("Work-type filters: %s", filter_work_types)
    if date_start or date_end:
        logger.info("Date filter: %s ~ %s", date_start or "-", date_end or "-")

    try:
        with db_session(db_path) as conn:
            records = fetch_training_data(
                conn,
                filter_regions=filter_regions or None,
                filter_work_types=filter_work_types or None,
                date_start=date_start,
                date_end=date_end,
            )

        raw_training_rows = len(records)
        if not records:
            message = (
                "No training records were found. Run `python main.py build` first or relax the filters."
            )
            logger.error(message)
            if train_run_id is not None:
                with db_session(db_path) as conn:
                    update_train_run(
                        conn,
                        train_run_id,
                        {
                            "completed_at": _utc_now_iso(),
                            "status": "failed",
                            "raw_training_rows": raw_training_rows,
                            "prepared_rows": 0,
                            "error_message": message,
                        },
                    )
            return None

        df_raw = pd.DataFrame(records)
        logger.info("Loaded %d raw training records", len(df_raw))

        df = prepare_features(df_raw, for_training=True)
        prepared_rows = len(df)
        if df.empty:
            message = (
                "Training rows were loaded, but all rows were filtered out during feature preparation."
            )
            logger.error(message)
            if train_run_id is not None:
                with db_session(db_path) as conn:
                    update_train_run(
                        conn,
                        train_run_id,
                        {
                            "completed_at": _utc_now_iso(),
                            "status": "failed",
                            "raw_training_rows": raw_training_rows,
                            "prepared_rows": prepared_rows,
                            "error_message": message,
                        },
                    )
            return None

        logger.info(
            "Prepared %d rows with P_ratio in [%.4f, %.4f]",
            len(df),
            df["P_ratio"].min(),
            df["P_ratio"].max(),
        )

        if len(df) < 30:
            logger.warning(
                "Training data is very small (%d rows). Model stability may be weak.",
                len(df),
            )

        df_sorted = df.sort_values("_dt", na_position="first").reset_index(drop=True)
        split_idx = max(int(len(df_sorted) * (1 - test_ratio)), 1)
        df_train = df_sorted.iloc[:split_idx].copy()
        df_test = df_sorted.iloc[split_idx:].copy()

        logger.info("Train rows=%d Test rows=%d", len(df_train), len(df_test))

        encoders: dict[str, LabelEncoder] = {}
        x_train = build_feature_matrix(df_train, encoders, fit=True)
        y_train = df_train["P_ratio"].values
        x_test = build_feature_matrix(df_test, encoders, fit=False)
        y_test = df_test["P_ratio"].values

        logger.info("Feature matrix shapes: X_train=%s X_test=%s", x_train.shape, x_test.shape)

        models: dict[float, GradientBoostingRegressor] = {}
        for quantile in QUANTILES:
            logger.info("Training quantile %.2f", quantile)
            model = GradientBoostingRegressor(
                loss="quantile",
                alpha=quantile,
                n_estimators=N_ESTIMATORS,
                max_depth=MAX_DEPTH,
                learning_rate=LEARNING_RATE,
                subsample=SUBSAMPLE,
                min_samples_leaf=MIN_SAMPLES_LEAF,
                random_state=42,
                verbose=0,
            )
            model.fit(x_train, y_train)
            models[quantile] = model
            logger.info("  quantile %.2f complete", quantile)

        median_quantile = 0.5 if 0.5 in QUANTILES else QUANTILES[len(QUANTILES) // 2]
        y_hat_train = models[median_quantile].predict(x_train)
        residuals = y_train - y_hat_train
        safety_margin = float(np.quantile(residuals, SAFETY_MARGIN_QUANTILE))

        logger.info(
            "Safety margin (residual Q%.2f): %+.6f",
            SAFETY_MARGIN_QUANTILE,
            safety_margin,
        )

        train_stats = {
            "n_train": len(df_train),
            "n_test": len(df_test),
            "quantiles": QUANTILES,
            "safety_margin": safety_margin,
        }

        if len(y_test) > 0:
            y_hat_test = models[median_quantile].predict(x_test)
            mae = _mae(y_test, y_hat_test)
            rmse = _rmse(y_test, y_hat_test)
            train_stats["test_mae"] = mae
            train_stats["test_rmse"] = rmse

            logger.info("Holdout metrics: MAE=%.5f RMSE=%.5f", mae, rmse)

            base_amounts = df_test["base_amount"].values
            true_est = df_test["est_price"].values
            p_hat_adj = (y_hat_test + safety_margin) * base_amounts
            bid_simulation = DEFAULT_LOWER_RATE * p_hat_adj + 1

            lower_limits = DEFAULT_LOWER_RATE * true_est
            n = len(true_est)

            inv_below = float(np.sum(bid_simulation < lower_limits) / n)
            inv_above = float(np.sum(bid_simulation > true_est) / n)
            valid_rate = 1.0 - inv_below - inv_above

            train_stats.update(
                {
                    "sim_inv_below": inv_below,
                    "sim_inv_above": inv_above,
                    "sim_valid_rate": valid_rate,
                }
            )

            logger.info(
                "Simulation at lower-limit+1: valid=%.1f%% below=%.2f%% above=%.2f%%",
                valid_rate * 100,
                inv_below * 100,
                inv_above * 100,
            )

            if verbose:
                for quantile, model in sorted(models.items()):
                    y_quantile = model.predict(x_test)
                    coverage = float(np.mean(y_test <= y_quantile))
                    logger.info(
                        "  Q%.2f empirical coverage: %.2f%% (target %.0f%%)",
                        quantile,
                        coverage * 100,
                        quantile * 100,
                    )

        bundle = {
            "models": models,
            "encoders": encoders,
            "feature_names": ALL_FEATURES,
            "categorical_features": CATEGORICAL_FEATURES,
            "numeric_features": NUMERIC_FEATURES,
            "quantiles": QUANTILES,
            "safety_margin": safety_margin,
            "train_stats": train_stats,
            "train_date": _utc_now_iso(),
            "filter_regions": filter_regions,
            "filter_work_types": filter_work_types,
            "date_start": date_start,
            "date_end": date_end,
        }

        output_path = Path(model_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("wb") as handle:
            pickle.dump(bundle, handle, protocol=pickle.HIGHEST_PROTOCOL)

        if train_run_id is not None:
            with db_session(db_path) as conn:
                update_train_run(
                    conn,
                    train_run_id,
                    {
                        "completed_at": _utc_now_iso(),
                        "status": "completed",
                        "raw_training_rows": raw_training_rows,
                        "prepared_rows": prepared_rows,
                        "n_train": int(train_stats.get("n_train", 0)),
                        "n_test": int(train_stats.get("n_test", 0)),
                        "test_mae": train_stats.get("test_mae"),
                        "test_rmse": train_stats.get("test_rmse"),
                        "sim_valid_rate": train_stats.get("sim_valid_rate"),
                        "sim_inv_below": train_stats.get("sim_inv_below"),
                        "sim_inv_above": train_stats.get("sim_inv_above"),
                        "safety_margin": safety_margin,
                        "quantiles": QUANTILES,
                    },
                )

        logger.info("Saved model bundle: %s", model_path)
        return bundle
    except Exception as exc:
        if train_run_id is not None:
            try:
                with db_session(db_path) as conn:
                    update_train_run(
                        conn,
                        train_run_id,
                        {
                            "completed_at": _utc_now_iso(),
                            "status": "failed",
                            "raw_training_rows": raw_training_rows,
                            "prepared_rows": prepared_rows,
                            "n_train": int(train_stats.get("n_train", 0)) if train_stats else 0,
                            "n_test": int(train_stats.get("n_test", 0)) if train_stats else 0,
                            "test_mae": train_stats.get("test_mae") if train_stats else None,
                            "test_rmse": train_stats.get("test_rmse") if train_stats else None,
                            "sim_valid_rate": train_stats.get("sim_valid_rate") if train_stats else None,
                            "sim_inv_below": train_stats.get("sim_inv_below") if train_stats else None,
                            "sim_inv_above": train_stats.get("sim_inv_above") if train_stats else None,
                            "safety_margin": safety_margin,
                            "quantiles": QUANTILES,
                            "error_message": str(exc)[:2000],
                        },
                    )
            except Exception:
                logger.exception("Could not persist train failure metadata.")
        raise
