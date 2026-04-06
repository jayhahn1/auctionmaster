"""Bid recommendation helpers for AuctionMaster."""

from __future__ import annotations

import logging
import math
import pickle
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from auctionmaster.config import (
    DEFAULT_LOWER_RATE,
    DEFAULT_TICK_UNIT,
    MODEL_PATH,
    MONTE_CARLO_SAMPLES,
    TARGET_INVALID_PROB,
)
from auctionmaster.features import build_feature_matrix, prepare_features

logger = logging.getLogger(__name__)

_bundle_cache: Optional[dict] = None


def load_model(model_path: str = MODEL_PATH) -> dict:
    """Load the trained model bundle from disk and cache it."""
    global _bundle_cache
    if _bundle_cache is None:
        path = Path(model_path)
        if not path.exists():
            raise FileNotFoundError(
                f"Model bundle not found: {model_path}\n"
                "Run `python main.py train` before requesting recommendations."
            )

        with path.open("rb") as handle:
            _bundle_cache = pickle.load(handle)

        logger.info(
            "Loaded model bundle from %s (train_date=%s, n_train=%s)",
            model_path,
            _bundle_cache.get("train_date", "?"),
            _bundle_cache.get("train_stats", {}).get("n_train", "?"),
        )
    return _bundle_cache


def reload_model(model_path: str = MODEL_PATH) -> dict:
    """Clear the in-memory cache and reload the model bundle."""
    global _bundle_cache
    _bundle_cache = None
    return load_model(model_path)


def tick_round_up(value: float, tick: int = DEFAULT_TICK_UNIT) -> int:
    """Round a value up to the next tick unit."""
    if tick <= 0:
        return int(math.ceil(value))
    return int(math.ceil(value / tick) * tick)


def _notice_to_df(notice: dict) -> pd.DataFrame:
    """Convert a runtime notice payload into the dataframe shape used by features."""
    base_amount = float(notice.get("base_amount", 0))
    if base_amount <= 0:
        raise ValueError(f"base_amount must be positive. Received: {base_amount}")

    row = {
        "notice_no": notice.get("notice_no", "LIVE"),
        "notice_ord": notice.get("notice_ord", "000"),
        "notice_name": notice.get("notice_name", ""),
        "org_name": notice.get("org_name", "__UNKNOWN__"),
        "region": notice.get("region", "__UNKNOWN__"),
        "work_type": notice.get("work_type", "__UNKNOWN__"),
        "base_amount": base_amount,
        "open_datetime": notice.get("open_datetime", ""),
        "est_price": base_amount,
        "win_bid": None,
        "second_bid": None,
        "bidders_count": None,
        "lower_rate": None,
    }
    return pd.DataFrame([row])


def _mc_find_best_delta(
    q20: float,
    q50: float,
    q80: float,
    safety_margin: float,
    base_amount: float,
    lower_rate: float,
    tick: int,
    n_samples: int = MONTE_CARLO_SAMPLES,
    target_invalid_prob: float = TARGET_INVALID_PROB,
) -> dict:
    """
    Use a triangular approximation over the predicted price ratio distribution.

    The search chooses the smallest positive delta that keeps the simulated
    invalid probability below the configured threshold when possible.
    """
    rng = np.random.default_rng(seed=42)

    p_ratio_samples = rng.triangular(
        left=min(q20, q50),
        mode=q50,
        right=max(q50, q80),
        size=n_samples,
    )
    p_sim = p_ratio_samples * base_amount
    p_hat_adj = (q50 + safety_margin) * base_amount

    max_delta = max(p_hat_adj * 0.01, 1_000_000)
    delta_grid = np.linspace(0.0, max_delta, 500)

    best_delta = float(max_delta)
    best_p_valid = 0.0
    best_p_inv_below = 1.0
    best_p_inv_above = 0.0

    for delta in delta_grid:
        bid_candidate = lower_rate * p_hat_adj + delta
        lower_limits = lower_rate * p_sim
        valid_mask = (bid_candidate >= lower_limits) & (bid_candidate <= p_sim)

        p_valid = float(np.mean(valid_mask))
        p_inv_below = float(np.mean(bid_candidate < lower_limits))
        p_inv_above = float(np.mean(bid_candidate > p_sim))

        if p_valid >= (1.0 - target_invalid_prob):
            best_delta = float(delta)
            best_p_valid = p_valid
            best_p_inv_below = p_inv_below
            best_p_inv_above = p_inv_above
            break
    else:
        best_valids: list[float] = []
        for delta in delta_grid:
            bid_candidate = lower_rate * p_hat_adj + delta
            lower_limits = lower_rate * p_sim
            p_valid = float(np.mean((bid_candidate >= lower_limits) & (bid_candidate <= p_sim)))
            best_valids.append(p_valid)

        best_idx = int(np.argmax(best_valids))
        best_delta = float(delta_grid[best_idx])
        best_p_valid = best_valids[best_idx]
        bid_best = lower_rate * p_hat_adj + best_delta
        best_p_inv_below = float(np.mean(bid_best < lower_rate * p_sim))
        best_p_inv_above = float(np.mean(bid_best > p_sim))

        logger.warning(
            "Target valid probability %.0f%% was not reached. Best available valid probability is %.1f%% at delta %.0f.",
            (1.0 - target_invalid_prob) * 100,
            best_p_valid * 100,
            best_delta,
        )

    p_ratio_stats = {
        "min": float(np.min(p_ratio_samples)),
        "q10": float(np.quantile(p_ratio_samples, 0.10)),
        "q25": float(np.quantile(p_ratio_samples, 0.25)),
        "q50": float(np.quantile(p_ratio_samples, 0.50)),
        "q75": float(np.quantile(p_ratio_samples, 0.75)),
        "q90": float(np.quantile(p_ratio_samples, 0.90)),
        "max": float(np.max(p_ratio_samples)),
    }

    return {
        "best_delta": best_delta,
        "p_valid_at_best": best_p_valid,
        "p_inv_below": best_p_inv_below,
        "p_inv_above": best_p_inv_above,
        "p_hat_adj": p_hat_adj,
        "p_ratio_stats": p_ratio_stats,
    }


def recommend_bid(
    notice: dict,
    lower_rate: float = DEFAULT_LOWER_RATE,
    tick: int = DEFAULT_TICK_UNIT,
    model_path: str = MODEL_PATH,
    n_mc_samples: int = MONTE_CARLO_SAMPLES,
) -> dict:
    """Generate a risk-aware bid recommendation for a single notice payload."""
    if "lower_rate" in notice and notice["lower_rate"]:
        raw_lower_rate = float(notice["lower_rate"])
        lower_rate = raw_lower_rate / 100.0 if raw_lower_rate > 1.0 else raw_lower_rate

    bundle = load_model(model_path)
    models = bundle["models"]
    encoders = bundle["encoders"]
    safety_margin = bundle["safety_margin"]

    df_row = _notice_to_df(notice)
    df_row = prepare_features(df_row, for_training=False)
    feature_matrix = build_feature_matrix(df_row, encoders, fit=False)

    preds: dict[float, float] = {}
    for quantile, model in sorted(models.items()):
        preds[quantile] = float(model.predict(feature_matrix)[0])

    sorted_quantiles = sorted(preds)
    q20 = preds.get(0.2, preds[sorted_quantiles[0]])
    q50 = preds.get(0.5, preds[sorted_quantiles[len(sorted_quantiles) // 2]])
    q80 = preds.get(0.8, preds[sorted_quantiles[-1]])

    q20 = min(q20, q50)
    q80 = max(q50, q80)

    base_amount = float(notice["base_amount"])

    mc = _mc_find_best_delta(
        q20=q20,
        q50=q50,
        q80=q80,
        safety_margin=safety_margin,
        base_amount=base_amount,
        lower_rate=lower_rate,
        tick=tick,
        n_samples=n_mc_samples,
    )

    p_hat_adj = mc["p_hat_adj"]
    lower_limit = lower_rate * p_hat_adj

    bid_candidate = tick_round_up(lower_rate * p_hat_adj + mc["best_delta"], tick)
    bid_min = tick_round_up(lower_limit, tick) + tick
    bid_recommended = max(bid_candidate, bid_min)
    bid_recommended = min(bid_recommended, int(p_hat_adj))

    bid_rate_est = (bid_recommended / p_hat_adj * 100.0) if p_hat_adj > 0 else None

    return {
        "base_amount": base_amount,
        "lower_rate": lower_rate,
        "safety_margin": safety_margin,
        "q20": q20,
        "q50": q50,
        "q80": q80,
        "p_hat_adj": (q50 + safety_margin),
        "est_price_hat": p_hat_adj,
        "lower_limit_hat": lower_limit,
        "bid_raw": lower_rate * p_hat_adj,
        "bid_recommended": bid_recommended,
        "bid_rate_est": bid_rate_est,
        "mc_best_delta": mc["best_delta"],
        "mc_p_valid": mc["p_valid_at_best"],
        "mc_p_inv_below": mc["p_inv_below"],
        "mc_p_inv_above": mc["p_inv_above"],
        "p_ratio_stats": mc["p_ratio_stats"],
    }


def backtest_single(
    notice: dict,
    actual_est_price: float,
    lower_rate: float = DEFAULT_LOWER_RATE,
    tick: int = DEFAULT_TICK_UNIT,
    model_path: str = MODEL_PATH,
    n_mc_samples: int = MONTE_CARLO_SAMPLES,
) -> dict:
    """Run a single retrospective validation against a known estimated price."""
    result = recommend_bid(
        notice,
        lower_rate=lower_rate,
        tick=tick,
        model_path=model_path,
        n_mc_samples=n_mc_samples,
    )

    actual_lower = lower_rate * actual_est_price
    bid = result["bid_recommended"]
    is_valid = (bid >= actual_lower) and (bid <= actual_est_price)
    diff = bid - actual_lower

    result.update(
        {
            "actual_est_price": actual_est_price,
            "actual_lower": actual_lower,
            "bid_vs_actual_lower_diff": diff,
            "is_valid": is_valid,
            "est_price_error": result["est_price_hat"] - actual_est_price,
            "est_price_error_pct": (
                (result["est_price_hat"] - actual_est_price) / actual_est_price * 100
            ),
        }
    )
    return result
