"""
recommend.py
============
?낆같媛 異붿쿇 ?붿쭊.

?듭떖 濡쒖쭅 (POC 湲곗?):
  1. ?낅젰 怨듦퀬???쇱쿂 ??遺꾩쐞???뚭? 紐⑤뜽濡?P_ratio (= ?덉젙媛寃?湲곗큹湲덉븸) ?덉륫
  2. P_hat_adj = (Q0.5 + safety_margin) 횞 base_amount  (蹂댁닔??異붿젙移?
  3. lower_limit = lower_rate 횞 P_hat_adj               (?섑븳 異붿젙)
  4. Monte Carlo: triangular(Q0.2, Q0.5, Q0.8) 遺꾪룷濡??덉젙媛寃??섑뵆留?
     ??P(?섑븳誘몃떖) ??灌 ??留뚯”?섎뒗 理쒖냼 ?명?(琯) ?먯깋
  5. bid* = max(tick_round(lower_limit + 1), tick_round(lower_rate 횞 P_hat_adj + 琯))
  6. 媛?쒕젅?? bid* ??P_hat_adj (?덇?珥덇낵 諛⑹?)

諛섑솚媛?
  bid_recommended    : 異붿쿇 ?ъ같媛 (??
  bid_rate_est       : 異붿쿇 ?ъ같瑜?= bid / P_hat_adj 횞 100 (%)
  mc_p_valid         : Monte Carlo ?좏슚 ?ъ같 ?뺣쪧
  mc_p_inv_below     : ?섑븳 誘몃떖 ?뺣쪧
  mc_p_inv_above     : ?덇? 珥덇낵 ?뺣쪧
  (湲고? 吏꾨떒媛??ы븿)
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

from auctionmaster.config import (
    DEFAULT_LOWER_RATE,
    DEFAULT_TICK_UNIT,
    MODEL_PATH,
    MONTE_CARLO_SAMPLES,
    TARGET_INVALID_PROB,
)
from auctionmaster.features import build_feature_matrix, prepare_features

logger = logging.getLogger(__name__)

# 紐⑤뜽 踰덈뱾 罹먯떆 (?숈씪 ?꾨줈?몄뒪 ???ъ궗??
_bundle_cache: Optional[dict] = None


# ??? 紐⑤뜽 濡쒕뱶 ????????????????????????????????????????????????????????????????

def load_model(model_path: str = MODEL_PATH) -> dict:
    """
    pickle濡???λ맂 紐⑤뜽 踰덈뱾??濡쒕뱶?⑸땲??(硫붾え由?罹먯떛 ?곸슜).
    """
    global _bundle_cache
    if _bundle_cache is None:
        path = Path(model_path)
        if not path.exists():
            raise FileNotFoundError(
                f"紐⑤뜽 ?뚯씪??李얠쓣 ???놁뒿?덈떎: {model_path}\n"
                f"癒쇱? 'python main.py train' ???ㅽ뻾?섏꽭??"
            )
        with path.open("rb") as f:
            _bundle_cache = pickle.load(f)
        logger.info(
            "紐⑤뜽 濡쒕뱶: %s  (?숈뒿?? %s  n_train: %d)",
            model_path,
            _bundle_cache.get("train_date", "?"),
            _bundle_cache.get("train_stats", {}).get("n_train", "?"),
        )
    return _bundle_cache


def reload_model(model_path: str = MODEL_PATH) -> dict:
    """罹먯떆瑜?臾댄슚?뷀븯怨?紐⑤뜽??媛뺤젣 ?щ줈?쒗빀?덈떎."""
    global _bundle_cache
    _bundle_cache = None
    return load_model(model_path)


# ??? 理쒖냼 ?⑥쐞 諛섏삱由??????????????????????????????????????????????????????????

def tick_round_up(value: float, tick: int = DEFAULT_TICK_UNIT) -> int:
    """
    value瑜?tick ?⑥쐞濡??щ┝?⑸땲??
    ?? tick_round_up(100.3, 10) ??110
    """
    if tick <= 0:
        return int(math.ceil(value))
    return int(math.ceil(value / tick) * tick)


# ??? 怨듦퀬 dict ???숈뒿 ?쇱쿂 蹂????????????????????????????????????????????????

def _notice_to_df(notice: dict) -> pd.DataFrame:
    """
    ?낅젰 怨듦퀬 dict瑜??쇱쿂 ?뚯씠?꾨씪?몄뿉 留욌뒗 DataFrame ?됱쑝濡?蹂?섑빀?덈떎.

    ?낅젰 怨듦퀬 ?꾩닔 ??
        base_amount   (int or float, ??
    ?좏깮 ??
        notice_name, org_name, region, work_type, open_datetime
    """
    base_amount = float(notice.get("base_amount", 0))
    if base_amount <= 0:
        raise ValueError(f"base_amount媛 ?좏슚?섏? ?딆뒿?덈떎: {base_amount}")

    row = {
        "notice_no":     notice.get("notice_no", "LIVE"),
        "notice_ord":    notice.get("notice_ord", "000"),
        "notice_name":   notice.get("notice_name", ""),
        "org_name":      notice.get("org_name", "__UNKNOWN__"),
        "region":        notice.get("region", "__UNKNOWN__"),
        "work_type":     notice.get("work_type", "__UNKNOWN__"),
        "base_amount":   base_amount,
        "open_datetime": notice.get("open_datetime", ""),
        # prepare_features媛 P_ratio 怨꾩궛???ㅽ궢?섎룄濡?for_training=False
        "est_price":     base_amount,  # dummy (?ъ슜 ????
        "win_bid":       None,
        "second_bid":    None,
        "bidders_count": None,
        "lower_rate":    None,
    }
    return pd.DataFrame([row])


# ??? Monte Carlo 理쒖쟻 ?명? ?먯깋 ??????????????????????????????????????????????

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
    ?쇨컖遺꾪룷(q20, q50, q80)濡??덉젙媛寃⑹쓣 ?쒕??덉씠?섑븯??
    P(?좏슚?ъ같) ??(1 - target_invalid_prob) 議곌굔??留뚯”?섎뒗
    ?섑븳 珥덇낵 理쒖냼 ?명?(琯)瑜??먯깋?⑸땲??

    bid(灌) = lower_rate 횞 P_hat_adj + 灌
    ?좏슚 議곌굔: lower_rate 횞 P_sim ??bid(灌) ??P_sim

    Returns
    -------
    dict:
        best_delta       : 理쒖쟻 灌 (??
        p_valid_at_best  : ?대떦 灌?먯꽌???좏슚 ?뺣쪧
        p_inv_below      : ?섑븳誘몃떖 ?뺣쪧
        p_inv_above      : ?덇?珥덇낵 ?뺣쪧
        p_hat_adj        : 議곗젙??P_hat (??
        p_ratio_stats    : {min, q10, q25, q50, q75, q90, max}
    """
    rng = np.random.default_rng(seed=42)

    # ?쇨컖遺꾪룷濡?P_ratio ?섑뵆留?
    p_ratio_samples = rng.triangular(
        left=min(q20, q50),
        mode=q50,
        right=max(q50, q80),
        size=n_samples,
    )
    # ?덉젙媛寃??쒕??덉씠??(??
    p_sim      = p_ratio_samples * base_amount
    p_hat_adj  = (q50 + safety_margin) * base_amount

    # ?명? 洹몃━?? 0 ~ 1% of P_hat_adj (珥섏킌?섍쾶)
    max_delta  = max(p_hat_adj * 0.01, 1_000_000)   # 理쒕? 1% ?먮뒗 100留뚯썝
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
        # 紐⑺몴 ?ъ꽦 遺덇? ??理쒕? ?좏슚?뺣쪧 吏???좏깮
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
            "紐⑺몴 ?좏슚?뺣쪧(%.0f%%)???ъ꽦?섏? 紐삵뻽?듬땲?? "
            "理쒕? ?ъ꽦媛? %.1f%% (灌=%.0f??",
            (1.0 - target_invalid_prob) * 100,
            best_p_valid * 100,
            best_delta,
        )

    # 遺꾪룷 ?듦퀎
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


# ??? 硫붿씤 異붿쿇 ?⑥닔 ???????????????????????????????????????????????????????????

def recommend_bid(
    notice: dict,
    lower_rate: float  = DEFAULT_LOWER_RATE,
    tick: int          = DEFAULT_TICK_UNIT,
    model_path: str    = MODEL_PATH,
    n_mc_samples: int  = MONTE_CARLO_SAMPLES,
) -> dict:
    """
    ?⑥씪 怨듦퀬??????낆같媛 異붿쿇???앹꽦?⑸땲??

    Parameters
    ----------
    notice : dict
        ?꾩닔: base_amount (??
        ?좏깮: notice_name, org_name, region, work_type, open_datetime,
              lower_rate (怨듦퀬 ?곸쓽 ?숈같?섑븳?? % ?⑥쐞)
    lower_rate : float
        ?숈같?섑븳??(0~1 踰붿쐞, 湲곕낯 0.89745)
        怨듦퀬 dict??'lower_rate' ?ㅺ? ?덉쑝硫?洹?媛?% ?⑥쐞)???ъ슜?⑸땲??
    tick : int
        理쒖냼 ?낆같 ?⑥쐞 ?먰솕 (湲곕낯 1??
    model_path : str
        ?숈뒿??紐⑤뜽 pickle ?뚯씪 寃쎈줈
    n_mc_samples : int
        Monte Carlo ?섑뵆 ??

    Returns
    -------
    dict:
        base_amount       : 湲곗큹湲덉븸 (??
        est_price_hat     : ?덉젙媛寃?異붿젙媛?(??
        lower_limit_hat   : ?섑븳湲덉븸 異붿젙媛?= lower_rate 횞 est_price_hat (??
        bid_recommended   : 異붿쿇 ?ъ같媛 (??
        bid_rate_est      : 異붿쿇 ?ъ같瑜?(%)
        q20, q50, q80     : P_ratio 遺꾩쐞???덉륫媛?
        safety_margin     : ?곸슜 ?덉쟾留덉쭊
        lower_rate        : ?ъ슜???숈같?섑븳??
        mc_p_valid        : Monte Carlo ?좏슚 ?ъ같 ?뺣쪧
        mc_p_inv_below    : ?섑븳誘몃떖 ?뺣쪧
        mc_p_inv_above    : ?덇?珥덇낵 ?뺣쪧
        mc_best_delta     : 理쒖쟻 ?명? (??
        p_ratio_stats     : ?쒕??덉씠??遺꾪룷 ?붿빟
    """
    # 怨듦퀬???숈같?섑븳?⑥씠 紐낆떆??寃쎌슦 ?ъ슜 (% ???뚯닔)
    if "lower_rate" in notice and notice["lower_rate"]:
        raw_lr = float(notice["lower_rate"])
        # 100% ?ㅼ????? 89.745) vs ?뚯닔(0.89745) ?먮룞 ?먮퀎
        lower_rate = raw_lr / 100.0 if raw_lr > 1.0 else raw_lr

    # ?? 1. 紐⑤뜽 濡쒕뱶 ??????????????????????????????????????????????????????????
    bundle        = load_model(model_path)
    models        = bundle["models"]
    encoders      = bundle["encoders"]
    safety_margin = bundle["safety_margin"]

    # ?? 2. ?쇱쿂 ?됰젹 ?앹꽦 ?????????????????????????????????????????????????????
    df_row = _notice_to_df(notice)
    df_row = prepare_features(df_row, for_training=False)
    X      = build_feature_matrix(df_row, encoders, fit=False)

    # ?? 3. 遺꾩쐞?섎퀎 P_ratio ?덉륫 ??????????????????????????????????????????????
    preds: dict[float, float] = {}
    for q, model in sorted(models.items()):
        preds[q] = float(model.predict(X)[0])

    sorted_qs = sorted(preds)
    q20 = preds.get(0.2, preds[sorted_qs[0]])
    q50 = preds.get(0.5, preds[sorted_qs[len(sorted_qs) // 2]])
    q80 = preds.get(0.8, preds[sorted_qs[-1]])

    # ?⑥“??蹂댁옣 (q20 ??q50 ??q80)
    q20 = min(q20, q50)
    q80 = max(q50, q80)

    base_amount = float(notice["base_amount"])

    # ?? 4. Monte Carlo 理쒖쟻 ?명? ?먯깋 ?????????????????????????????????????????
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

    # ?? 5. 異붿쿇 ?낆같媛 怨꾩궛 ???????????????????????????????????????????????????
    # 湲곕낯: lower_rate 횞 P_hat_adj + best_delta, ?щ┝
    bid_candidate = tick_round_up(lower_rate * p_hat_adj + mc["best_delta"], tick)

    # ?섑븳 誘몃쭔 諛⑹?: ?섑븳 + 1 tick ?댁긽 蹂댁옣
    bid_min = tick_round_up(lower_limit, tick) + tick
    bid_recommended = max(bid_candidate, bid_min)

    # 媛?쒕젅?? ?덇?珥덇낵 諛⑹? (P_hat_adj ?댄븯)
    bid_recommended = min(bid_recommended, int(p_hat_adj))

    # 理쒖쥌 ?ъ같瑜?
    bid_rate_est = (bid_recommended / p_hat_adj * 100.0) if p_hat_adj > 0 else None

    return {
        # ?낅젰 / 湲곕낯媛?
        "base_amount":       base_amount,
        "lower_rate":        lower_rate,
        "safety_margin":     safety_margin,
        # ?덉륫
        "q20":               q20,
        "q50":               q50,
        "q80":               q80,
        "p_hat_adj":         (q50 + safety_margin),         # P_ratio 湲곗?
        "est_price_hat":     p_hat_adj,                     # ?먰솕 湲곗? (??
        "lower_limit_hat":   lower_limit,                   # ?먰솕 ?섑븳 (??
        # 異붿쿇
        "bid_raw":           lower_rate * p_hat_adj,        # 蹂댁젙 ???먯떆媛?
        "bid_recommended":   bid_recommended,               # 理쒖쥌 異붿쿇 ?ъ같媛 (??
        "bid_rate_est":      bid_rate_est,                  # 異붿쿇 ?ъ같瑜?(%)
        # Monte Carlo 寃곌낵
        "mc_best_delta":     mc["best_delta"],
        "mc_p_valid":        mc["p_valid_at_best"],
        "mc_p_inv_below":    mc["p_inv_below"],
        "mc_p_inv_above":    mc["p_inv_above"],
        "p_ratio_stats":     mc["p_ratio_stats"],
    }


# ??? 諛깊뀒?ㅽ듃 ?ы띁 (?좏깮 ?ъ슜) ????????????????????????????????????????????????

def backtest_single(
    notice: dict,
    actual_est_price: float,
    lower_rate: float  = DEFAULT_LOWER_RATE,
    tick: int          = DEFAULT_TICK_UNIT,
    model_path: str    = MODEL_PATH,
) -> dict:
    """
    ?⑥씪 怨듦퀬?????異붿쿇 寃곌낵? ?ㅼ젣 ?덉젙媛寃⑹쓣 鍮꾧탳?⑸땲??
    諛깊뀒?ㅽ듃 / 寃利?紐⑹쟻?쇰줈 ?ъ슜?⑸땲??

    Returns
    -------
    recommend_bid 寃곌낵 + ?ㅼ쓬 異붽? ?꾨뱶:
        actual_est_price  : ?ㅼ젣 ?덉젙媛寃?
        actual_lower      : ?ㅼ젣 ?섑븳 = lower_rate 횞 actual_est_price
        bid_vs_actual_lower_diff : bid - actual_lower  (?묒닔 = ?섑븳 珥덇낵 = ?좏슚)
        is_valid          : ?좏슚 ?ъ같 ?щ? (?섑븳 ?댁긽 & ?덇? ?댄븯)
        est_price_error   : est_price_hat - actual_est_price
        est_price_error_pct: ?ㅼ감??(%)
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

