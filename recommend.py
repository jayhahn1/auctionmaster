"""
recommend.py
============
입찰가 추천 엔진.

핵심 로직 (POC 기준):
  1. 입력 공고의 피처 → 분위수 회귀 모델로 P_ratio (= 예정가격/기초금액) 예측
  2. P_hat_adj = (Q0.5 + safety_margin) × base_amount  (보수적 추정치)
  3. lower_limit = lower_rate × P_hat_adj               (하한 추정)
  4. Monte Carlo: triangular(Q0.2, Q0.5, Q0.8) 분포로 예정가격 샘플링
     → P(하한미달) ≤ δ 을 만족하는 최소 델타(ε) 탐색
  5. bid* = max(tick_round(lower_limit + 1), tick_round(lower_rate × P_hat_adj + ε))
  6. 가드레일: bid* ≤ P_hat_adj (예가초과 방지)

반환값:
  bid_recommended    : 추천 투찰가 (원)
  bid_rate_est       : 추천 투찰률 = bid / P_hat_adj × 100 (%)
  mc_p_valid         : Monte Carlo 유효 투찰 확률
  mc_p_inv_below     : 하한 미달 확률
  mc_p_inv_above     : 예가 초과 확률
  (기타 진단값 포함)
"""

import logging
import math
import pickle
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.preprocessing import LabelEncoder

from config import (
    DEFAULT_LOWER_RATE,
    DEFAULT_TICK_UNIT,
    MODEL_PATH,
    MONTE_CARLO_SAMPLES,
    TARGET_INVALID_PROB,
)
from features import build_feature_matrix, prepare_features

logger = logging.getLogger(__name__)

# 모델 번들 캐시 (동일 프로세스 내 재사용)
_bundle_cache: Optional[dict] = None


# ─── 모델 로드 ────────────────────────────────────────────────────────────────

def load_model(model_path: str = MODEL_PATH) -> dict:
    """
    pickle로 저장된 모델 번들을 로드합니다 (메모리 캐싱 적용).
    """
    global _bundle_cache
    if _bundle_cache is None:
        path = Path(model_path)
        if not path.exists():
            raise FileNotFoundError(
                f"모델 파일을 찾을 수 없습니다: {model_path}\n"
                f"먼저 'python main.py train' 을 실행하세요."
            )
        with path.open("rb") as f:
            _bundle_cache = pickle.load(f)
        logger.info(
            "모델 로드: %s  (학습일: %s  n_train: %d)",
            model_path,
            _bundle_cache.get("train_date", "?"),
            _bundle_cache.get("train_stats", {}).get("n_train", "?"),
        )
    return _bundle_cache


def reload_model(model_path: str = MODEL_PATH) -> dict:
    """캐시를 무효화하고 모델을 강제 재로드합니다."""
    global _bundle_cache
    _bundle_cache = None
    return load_model(model_path)


# ─── 최소 단위 반올림 ─────────────────────────────────────────────────────────

def tick_round_up(value: float, tick: int = DEFAULT_TICK_UNIT) -> int:
    """
    value를 tick 단위로 올림합니다.
    예: tick_round_up(100.3, 10) → 110
    """
    if tick <= 0:
        return int(math.ceil(value))
    return int(math.ceil(value / tick) * tick)


# ─── 공고 dict → 학습 피처 변환 ──────────────────────────────────────────────

def _notice_to_df(notice: dict) -> pd.DataFrame:
    """
    입력 공고 dict를 피처 파이프라인에 맞는 DataFrame 행으로 변환합니다.

    입력 공고 필수 키:
        base_amount   (int or float, 원)
    선택 키:
        notice_name, org_name, region, work_type, open_datetime
    """
    base_amount = float(notice.get("base_amount", 0))
    if base_amount <= 0:
        raise ValueError(f"base_amount가 유효하지 않습니다: {base_amount}")

    row = {
        "notice_no":     notice.get("notice_no", "LIVE"),
        "notice_ord":    notice.get("notice_ord", "000"),
        "notice_name":   notice.get("notice_name", ""),
        "org_name":      notice.get("org_name", "__UNKNOWN__"),
        "region":        notice.get("region", "__UNKNOWN__"),
        "work_type":     notice.get("work_type", "__UNKNOWN__"),
        "base_amount":   base_amount,
        "open_datetime": notice.get("open_datetime", ""),
        # prepare_features가 P_ratio 계산을 스킵하도록 for_training=False
        "est_price":     base_amount,  # dummy (사용 안 함)
        "win_bid":       None,
        "second_bid":    None,
        "bidders_count": None,
        "lower_rate":    None,
    }
    return pd.DataFrame([row])


# ─── Monte Carlo 최적 델타 탐색 ──────────────────────────────────────────────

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
    삼각분포(q20, q50, q80)로 예정가격을 시뮬레이션하여
    P(유효투찰) ≥ (1 - target_invalid_prob) 조건을 만족하는
    하한 초과 최소 델타(ε)를 탐색합니다.

    bid(δ) = lower_rate × P_hat_adj + δ
    유효 조건: lower_rate × P_sim ≤ bid(δ) ≤ P_sim

    Returns
    -------
    dict:
        best_delta       : 최적 δ (원)
        p_valid_at_best  : 해당 δ에서의 유효 확률
        p_inv_below      : 하한미달 확률
        p_inv_above      : 예가초과 확률
        p_hat_adj        : 조정된 P_hat (원)
        p_ratio_stats    : {min, q10, q25, q50, q75, q90, max}
    """
    rng = np.random.default_rng(seed=42)

    # 삼각분포로 P_ratio 샘플링
    p_ratio_samples = rng.triangular(
        left=min(q20, q50),
        mode=q50,
        right=max(q50, q80),
        size=n_samples,
    )
    # 예정가격 시뮬레이션 (원)
    p_sim      = p_ratio_samples * base_amount
    p_hat_adj  = (q50 + safety_margin) * base_amount

    # 델타 그리드: 0 ~ 1% of P_hat_adj (촘촘하게)
    max_delta  = max(p_hat_adj * 0.01, 1_000_000)   # 최대 1% 또는 100만원
    n_steps    = 500
    delta_grid = np.linspace(0.0, max_delta, n_steps)

    best_delta      = float(max_delta)  # fallback
    best_p_valid    = 0.0
    best_p_inv_below = 1.0
    best_p_inv_above = 0.0

    for delta in delta_grid:
        bid_candidate  = lower_rate * p_hat_adj + delta
        lower_limits   = lower_rate * p_sim
        valid_mask     = (bid_candidate >= lower_limits) & (bid_candidate <= p_sim)

        p_valid    = float(np.mean(valid_mask))
        p_inv_below = float(np.mean(bid_candidate < lower_limits))
        p_inv_above = float(np.mean(bid_candidate > p_sim))

        if p_valid >= (1.0 - target_invalid_prob):
            best_delta       = delta
            best_p_valid     = p_valid
            best_p_inv_below = p_inv_below
            best_p_inv_above = p_inv_above
            break
    else:
        # 목표 달성 불가 → 최대 유효확률 지점 선택
        best_valids = []
        for delta in delta_grid:
            bid_c = lower_rate * p_hat_adj + delta
            ll    = lower_rate * p_sim
            pv    = float(np.mean((bid_c >= ll) & (bid_c <= p_sim)))
            best_valids.append(pv)
        best_idx         = int(np.argmax(best_valids))
        best_delta       = float(delta_grid[best_idx])
        best_p_valid     = best_valids[best_idx]
        bid_best         = lower_rate * p_hat_adj + best_delta
        best_p_inv_below = float(np.mean(bid_best < lower_rate * p_sim))
        best_p_inv_above = float(np.mean(bid_best > p_sim))
        logger.warning(
            "목표 유효확률(%.0f%%)을 달성하지 못했습니다. "
            "최대 달성값: %.1f%% (δ=%.0f원)",
            (1.0 - target_invalid_prob) * 100,
            best_p_valid * 100,
            best_delta,
        )

    # 분포 통계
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
        "best_delta":      best_delta,
        "p_valid_at_best": best_p_valid,
        "p_inv_below":     best_p_inv_below,
        "p_inv_above":     best_p_inv_above,
        "p_hat_adj":       p_hat_adj,
        "p_ratio_stats":   p_ratio_stats,
    }


# ─── 메인 추천 함수 ───────────────────────────────────────────────────────────

def recommend_bid(
    notice: dict,
    lower_rate: float  = DEFAULT_LOWER_RATE,
    tick: int          = DEFAULT_TICK_UNIT,
    model_path: str    = MODEL_PATH,
    n_mc_samples: int  = MONTE_CARLO_SAMPLES,
) -> dict:
    """
    단일 공고에 대한 입찰가 추천을 생성합니다.

    Parameters
    ----------
    notice : dict
        필수: base_amount (원)
        선택: notice_name, org_name, region, work_type, open_datetime,
              lower_rate (공고 상의 낙찰하한율, % 단위)
    lower_rate : float
        낙찰하한율 (0~1 범위, 기본 0.89745)
        공고 dict에 'lower_rate' 키가 있으면 그 값(% 단위)을 사용합니다.
    tick : int
        최소 입찰 단위 원화 (기본 1원)
    model_path : str
        학습된 모델 pickle 파일 경로
    n_mc_samples : int
        Monte Carlo 샘플 수

    Returns
    -------
    dict:
        base_amount       : 기초금액 (원)
        est_price_hat     : 예정가격 추정값 (원)
        lower_limit_hat   : 하한금액 추정값 = lower_rate × est_price_hat (원)
        bid_recommended   : 추천 투찰가 (원)
        bid_rate_est      : 추천 투찰률 (%)
        q20, q50, q80     : P_ratio 분위수 예측값
        safety_margin     : 적용 안전마진
        lower_rate        : 사용된 낙찰하한율
        mc_p_valid        : Monte Carlo 유효 투찰 확률
        mc_p_inv_below    : 하한미달 확률
        mc_p_inv_above    : 예가초과 확률
        mc_best_delta     : 최적 델타 (원)
        p_ratio_stats     : 시뮬레이션 분포 요약
    """
    # 공고에 낙찰하한율이 명시된 경우 사용 (% → 소수)
    if "lower_rate" in notice and notice["lower_rate"]:
        raw_lr = float(notice["lower_rate"])
        # 100% 스케일(예: 89.745) vs 소수(0.89745) 자동 판별
        lower_rate = raw_lr / 100.0 if raw_lr > 1.0 else raw_lr

    # ── 1. 모델 로드 ──────────────────────────────────────────────────────────
    bundle        = load_model(model_path)
    models        = bundle["models"]
    encoders      = bundle["encoders"]
    safety_margin = bundle["safety_margin"]

    # ── 2. 피처 행렬 생성 ─────────────────────────────────────────────────────
    df_row = _notice_to_df(notice)
    df_row = prepare_features(df_row, for_training=False)
    X      = build_feature_matrix(df_row, encoders, fit=False)

    # ── 3. 분위수별 P_ratio 예측 ──────────────────────────────────────────────
    preds: dict[float, float] = {}
    for q, model in sorted(models.items()):
        preds[q] = float(model.predict(X)[0])

    sorted_qs = sorted(preds)
    q20 = preds.get(0.2, preds[sorted_qs[0]])
    q50 = preds.get(0.5, preds[sorted_qs[len(sorted_qs) // 2]])
    q80 = preds.get(0.8, preds[sorted_qs[-1]])

    # 단조성 보장 (q20 ≤ q50 ≤ q80)
    q20 = min(q20, q50)
    q80 = max(q50, q80)

    base_amount = float(notice["base_amount"])

    # ── 4. Monte Carlo 최적 델타 탐색 ─────────────────────────────────────────
    mc = _mc_find_best_delta(
        q20=q20, q50=q50, q80=q80,
        safety_margin=safety_margin,
        base_amount=base_amount,
        lower_rate=lower_rate,
        tick=tick,
        n_samples=n_mc_samples,
    )

    p_hat_adj   = mc["p_hat_adj"]
    lower_limit = lower_rate * p_hat_adj

    # ── 5. 추천 입찰가 계산 ───────────────────────────────────────────────────
    # 기본: lower_rate × P_hat_adj + best_delta, 올림
    bid_candidate = tick_round_up(lower_rate * p_hat_adj + mc["best_delta"], tick)

    # 하한 미만 방지: 하한 + 1 tick 이상 보장
    bid_min = tick_round_up(lower_limit, tick) + tick
    bid_recommended = max(bid_candidate, bid_min)

    # 가드레일: 예가초과 방지 (P_hat_adj 이하)
    bid_recommended = min(bid_recommended, int(p_hat_adj))

    # 최종 투찰률
    bid_rate_est = (bid_recommended / p_hat_adj * 100.0) if p_hat_adj > 0 else None

    return {
        # 입력 / 기본값
        "base_amount":       base_amount,
        "lower_rate":        lower_rate,
        "safety_margin":     safety_margin,
        # 예측
        "q20":               q20,
        "q50":               q50,
        "q80":               q80,
        "p_hat_adj":         (q50 + safety_margin),         # P_ratio 기준
        "est_price_hat":     p_hat_adj,                     # 원화 기준 (원)
        "lower_limit_hat":   lower_limit,                   # 원화 하한 (원)
        # 추천
        "bid_raw":           lower_rate * p_hat_adj,        # 보정 전 원시값
        "bid_recommended":   bid_recommended,               # 최종 추천 투찰가 (원)
        "bid_rate_est":      bid_rate_est,                  # 추천 투찰률 (%)
        # Monte Carlo 결과
        "mc_best_delta":     mc["best_delta"],
        "mc_p_valid":        mc["p_valid_at_best"],
        "mc_p_inv_below":    mc["p_inv_below"],
        "mc_p_inv_above":    mc["p_inv_above"],
        "p_ratio_stats":     mc["p_ratio_stats"],
    }


# ─── 백테스트 헬퍼 (선택 사용) ────────────────────────────────────────────────

def backtest_single(
    notice: dict,
    actual_est_price: float,
    lower_rate: float  = DEFAULT_LOWER_RATE,
    tick: int          = DEFAULT_TICK_UNIT,
    model_path: str    = MODEL_PATH,
) -> dict:
    """
    단일 공고에 대해 추천 결과와 실제 예정가격을 비교합니다.
    백테스트 / 검증 목적으로 사용합니다.

    Returns
    -------
    recommend_bid 결과 + 다음 추가 필드:
        actual_est_price  : 실제 예정가격
        actual_lower      : 실제 하한 = lower_rate × actual_est_price
        bid_vs_actual_lower_diff : bid - actual_lower  (양수 = 하한 초과 = 유효)
        is_valid          : 유효 투찰 여부 (하한 이상 & 예가 이하)
        est_price_error   : est_price_hat - actual_est_price
        est_price_error_pct: 오차율 (%)
    """
    result = recommend_bid(notice, lower_rate=lower_rate, tick=tick, model_path=model_path)

    actual_lower = lower_rate * actual_est_price
    bid = result["bid_recommended"]
    is_valid = (bid >= actual_lower) and (bid <= actual_est_price)
    diff = bid - actual_lower

    result.update({
        "actual_est_price":        actual_est_price,
        "actual_lower":            actual_lower,
        "bid_vs_actual_lower_diff":diff,
        "is_valid":                is_valid,
        "est_price_error":         result["est_price_hat"] - actual_est_price,
        "est_price_error_pct":     (result["est_price_hat"] - actual_est_price)
                                   / actual_est_price * 100,
    })
    return result
