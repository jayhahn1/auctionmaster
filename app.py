"""
app.py  –  나라장터 공사 입찰가 추천 UI
=========================================
실행:  streamlit run app.py
"""

import os, sys, pickle, sqlite3, shutil
from datetime import datetime, date as date_cls, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st

# ── 경로 설정 ──────────────────────────────────────────────────────────────────
PROJECT_DIR    = Path(__file__).parent.resolve()
sys.path.insert(0, str(PROJECT_DIR))
DB_PATH         = str(PROJECT_DIR / "g2b_data.db")
MODEL_PATH      = str(PROJECT_DIR / "g2b_model.pkl")
TEMP_MODEL_PATH = str(PROJECT_DIR / "g2b_model_temp.pkl")
CRAWL_CACHE_PATH = str(PROJECT_DIR / "crawl_cache.json")
CRAWL_CACHE_TTL  = 86_400  # 24시간(초)

# ── my_bids 테이블 초기화 ──────────────────────────────────────────────────────
from db import (
    init_my_bids, upsert_my_bid, get_my_bids, get_my_bid,
    get_pending_my_bids, update_my_bid_result, delete_my_bid, get_connection,
)
init_my_bids(DB_PATH)


# ── 유틸리티 함수 ──────────────────────────────────────────────────────────────

def _parse_g2b_dt(s: str):
    """G2B API 날짜/시간 문자열 → datetime (파싱 실패 시 None)."""
    if not s:
        return None
    for fmt in ("%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d %H:%M", "%Y%m%d %H%M", "%Y%m%d%H%M",
                "%Y%m%d %H%M%S", "%Y/%m/%d"):
        try:
            return datetime.strptime(s.strip(), fmt)
        except ValueError:
            pass
    return None


def _safe_f(v):
    """안전한 float 변환."""
    if v is None:
        return None
    try:
        return float(str(v).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def _days_until(openg_dt: datetime) -> int | None:
    """개찰일까지 남은 일수 (음수 = 이미 지남)."""
    if not openg_dt:
        return None
    return int((openg_dt - datetime.now()).total_seconds() / 86400)


@st.cache_data(show_spinner=False, ttl=300)
def _crawl_live_notices(
    filter_regions: tuple,
    filter_work_types: tuple,
    days_back: int = 90,
    include_unknown_wt: bool = False,
    accessible_only: bool = True,
    my_region: str = "경기도 광주시",
) -> list[dict]:
    """
    나라장터 API에서 입찰공고 목록을 크롤링합니다.
    결과는 5분간 캐시됩니다 (버튼으로 갱신 가능).
    """
    from api_client import fetch_bid_notice_list
    from ingest import _date_chunks
    from features import infer_region

    now    = datetime.now()
    start  = date_cls.today() - timedelta(days=days_back)
    end    = date_cls.today()
    seen   = set()
    result = []

    for bgn_dt, end_dt in _date_chunks(start, end, chunk_days=7):
        for item in fetch_bid_notice_list(bgn_dt, end_dt, page_size=999):
            notice_no = str(item.get("bidNtceNo") or "").strip()
            if not notice_no or notice_no in seen:
                continue

            region_raw      = str(item.get("cnstrtsiteRgnNm") or "").strip()
            org             = str(item.get("ntceInsttNm")     or "").strip()
            wt              = str(item.get("mainCnsttyNm")    or "").strip()
            wt_share        = str(item.get("cnsttyAccotShreRateList") or "").strip()
            indstry_lmt_yn  = str(item.get("indstrytyLmtYn")  or "N").strip()
            corp_rgn_lmt_yn = str(item.get("cmmnSpldmdCorpRgnLmtYn") or "N").strip()
            # 업종제한사항: mainCnsttyNm 또는 cnsttyAccotShreRateList 에서 체크
            wt_combined = wt + " " + wt_share

            # 지역 필터 (공사현장 or 발주기관)
            if filter_regions:
                combined = region_raw + " " + org
                if not any(kw in combined for kw in filter_regions):
                    continue

            # ── 참가가능 지역제한 필터 ────────────────────────────────────────
            # 회사소재지(my_region)가 참가가능지역에 포함되는지 판단
            # API는 제한Y/N만 제공 → 현장지역(cnstrtsiteRgnNm)을 제한지역으로 근사
            if accessible_only and corp_rgn_lmt_yn == "Y":
                # my_region의 도 이름 추출 (예: "경기도 광주시" → "경기도")
                _my_province = my_region.split()[0] if my_region.split() else my_region
                # 현장지역이 도(province) 단위이면 → 도 안의 모든 시군 참가 가능
                # 현장지역이 시/군 단위이면 → 해당 시군 소재 업체만 참가 가능
                _rgn_words = region_raw.split()
                if len(_rgn_words) <= 1:
                    # "경기도" 한 단어 = 도 단위 → 같은 도면 참가 가능
                    _accessible = _my_province in region_raw
                else:
                    # "경기도 광주시" 두 단어 이상 = 시/군 단위 제한
                    # → my_region이 해당 시/군과 일치해야 참가 가능
                    _accessible = any(w in my_region for w in _rgn_words[1:])
                if not _accessible:
                    continue

            # 공종 필터
            if filter_work_types:
                if wt_combined.strip():
                    # API에 업종 정보가 있으면 → 키워드 매칭
                    if not any(kw in wt_combined for kw in filter_work_types):
                        continue
                else:
                    # API에 업종 정보 없음
                    if indstry_lmt_yn == "N":
                        pass  # 업종 무제한 → 항상 포함
                    elif not include_unknown_wt:
                        # 업종제한Y이지만 API 미제공 → 체크박스 설정에 따름
                        continue

            openg_str      = str(item.get("opengDt")    or "").strip()
            bid_close_str  = str(item.get("bidClseDt")  or "").strip()

            openg_dt = _parse_g2b_dt(openg_str)
            # 이미 개찰된 공고 제외
            if openg_dt and openg_dt < now:
                continue

            region = region_raw or infer_region(org)
            # 기초금액 산정 (모델 학습 기준 = 부가세 포함 금액)
            # 1순위: bssamt (개찰결과 API에서는 직접 제공, 공고목록 API에는 없음)
            # 2순위: presmptPrce(추정가격, 부가세 제외) + VAT(부가가치세) = 기초금액 추정
            # 3순위: presmptPrce 단독 (VAT 필드 없는 경우 최후 폴백)
            _presmpt = _safe_f(item.get("presmptPrce"))
            _vat     = _safe_f(item.get("VAT"))
            bssamt   = (
                _safe_f(item.get("bssamt"))
                or ((_presmpt + _vat) if _presmpt and _vat else None)
                or (_presmpt * 1.1  if _presmpt else None)
                or _presmpt
            )
            bid_method = str(item.get("sucsfbidMthdNm") or "").strip()
            detail_url = str(item.get("bidNtceDtlUrl") or "").strip()

            # 업종 표시용 문자열 결정
            # 1순위: mainCnsttyNm
            # 2순위: cnsttyAccotShreRateList 파싱 (예: "[조경식재ㆍ시설물공사업^100]" → "조경식재ㆍ시설물공사업")
            # 3순위: 업종제한Y → "업종제한있음(공고확인)" / N → "업종 무제한"
            if wt:
                wt_display = wt
            elif wt_share:
                import re as _re
                _types = _re.findall(r'\[([^\^]+)\^', wt_share)
                if _types:
                    wt_display = _types[0] if len(_types) == 1 else f"{_types[0]} 외 {len(_types)-1}종"
                else:
                    wt_display = wt_share
            elif indstry_lmt_yn == "Y":
                wt_display = "업종제한있음(공고확인)"
            else:
                wt_display = "업종 무제한"

            seen.add(notice_no)
            result.append({
                "notice_no":        notice_no,
                "notice_name":      str(item.get("bidNtceNm") or "").strip(),
                "org_name":         org,
                "region":           region,
                "work_type":        wt,          # 필터용 원본
                "work_type_disp":   wt_display,  # 화면 표시용
                "indstry_lmt_yn":   indstry_lmt_yn,
                "corp_rgn_lmt_yn":  corp_rgn_lmt_yn,  # 지역제한여부 Y/N
                "base_amount":      bssamt,
                "lower_rate":       _safe_f(item.get("sucsfbidLwltRate")),
                "bid_deadline":     bid_close_str,
                "open_datetime":    openg_str,
                "openg_dt":         openg_dt,
                "bid_method":       bid_method,
                "detail_url":       detail_url,
            })

    result.sort(key=lambda x: x.get("open_datetime") or "9999")
    return result


def _lookup_notices_by_no(notice_nos: list[str]) -> list[dict]:
    """
    공고번호 목록으로 나라장터 API에서 직접 공고 정보를 조회합니다.
    'R26BK01359096-000' 형식의 번호도 처리합니다.
    """
    from api_client import fetch_bid_notice_by_no
    from features import infer_region

    results = []
    for raw_no in notice_nos:
        raw_no = raw_no.strip()
        if not raw_no:
            continue
        # "R26BK01359096-000" → 공고번호=R26BK01359096, 차수=000
        notice_no  = raw_no.split("-")[0].strip() if "-" in raw_no else raw_no
        notice_ord = raw_no.split("-")[1].strip() if "-" in raw_no else "000"

        items = list(fetch_bid_notice_by_no(notice_no, max_retries=3))
        if not items:
            # 차수 포함 버전도 시도
            items = list(fetch_bid_notice_by_no(raw_no, max_retries=2))

        if items:
            item = items[0]
            region_raw = str(item.get("cnstrtsiteRgnNm") or "").strip()
            org        = str(item.get("ntceInsttNm")     or "").strip()
            wt         = str(item.get("mainCnsttyNm")    or "").strip()
            openg_str  = str(item.get("opengDt")         or "").strip()
            # bssamt 없으면 presmptPrce(예정가격) 폴백
            bssamt     = _safe_f(item.get("bssamt")) or _safe_f(item.get("presmptPrce"))
            bid_method = str(item.get("sucsfbidMthdNm") or "").strip()
            detail_url = str(item.get("bidNtceDtlUrl")  or "").strip()
            results.append({
                "notice_no":    str(item.get("bidNtceNo") or notice_no),
                "notice_name":  str(item.get("bidNtceNm") or "").strip(),
                "org_name":     org,
                "region":       region_raw or infer_region(org),
                "work_type":    wt,
                "base_amount":  bssamt,
                "lower_rate":   _safe_f(item.get("sucsfbidLwltRate")),
                "bid_deadline": str(item.get("bidClseDt") or "").strip(),
                "open_datetime": openg_str,
                "openg_dt":     _parse_g2b_dt(openg_str),
                "bid_method":   bid_method,
                "detail_url":   detail_url,
                "_found": True,
            })
        else:
            # API에서 못 찾은 경우 → 공고번호만 있는 stub
            results.append({
                "notice_no":   notice_no,
                "notice_name": f"(조회 실패: {raw_no})",
                "org_name": "", "region": "", "work_type": "",
                "base_amount": None, "lower_rate": None,
                "bid_deadline": "", "open_datetime": "", "openg_dt": None,
                "_found": False,
            })
    return results


def _check_openg_results(pending_bids: list[dict]) -> dict:
    """
    개찰결과 API로 pending 투찰들의 결과를 확인합니다.
    반환: {notice_no: {win_bid, progress, corp_info, bidders_count}}
    """
    from api_client import fetch_openg_result_list

    results = {}
    for bid in pending_bids:
        openg_dt = _parse_g2b_dt(bid.get("open_datetime") or "")
        if not openg_dt:
            continue
        date_str = openg_dt.strftime("%Y%m%d")
        bgn = date_str + "0000"
        end = date_str + "2359"
        for item in fetch_openg_result_list(bgn, end):
            if item.get("bidNtceNo") == bid["notice_no"]:
                corp_info = item.get("opengCorpInfo") or ""
                win_bid   = None
                if corp_info and "^" in corp_info and corp_info != "낙찰예정자 다수":
                    parts = corp_info.split("^")
                    if len(parts) >= 4:
                        win_bid = _safe_f(parts[3])
                results[bid["notice_no"]] = {
                    "win_bid":       win_bid,
                    "progress":      item.get("progrsDivCdNm") or "",
                    "corp_info":     corp_info,
                    "bidders_count": item.get("prtcptCnum"),
                }
                break
    return results

# ── 페이지 설정 ────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="나라장터 입찰가 추천",
    page_icon="🏗️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── 스타일 ─────────────────────────────────────────────────────────────────────
st.markdown("""
<style>
  .metric-box {
    background: #f0f4ff; border-radius: 10px;
    padding: 16px 20px; margin: 6px 0;
  }
  .result-bid {
    font-size: 2.4rem; font-weight: 800; color: #1a3caa;
    letter-spacing: -1px;
  }
  .result-label { font-size: 0.85rem; color: #666; margin-bottom: 2px; }
  .formula-box {
    background: #1e1e1e; color: #d4d4d4; border-radius: 8px;
    padding: 14px 18px; font-family: monospace; font-size: 0.88rem;
    line-height: 1.7;
  }
  .warn-box {
    background: #fff8e1; border-left: 4px solid #f9a825;
    padding: 10px 14px; border-radius: 4px; font-size: 0.88rem;
  }
  .good-box {
    background: #e8f5e9; border-left: 4px solid #43a047;
    padding: 10px 14px; border-radius: 4px; font-size: 0.88rem;
  }
</style>
""", unsafe_allow_html=True)


# ══════════════════════════════════════════════════════════════════════════════
# 데이터 로더 (캐시)
# ══════════════════════════════════════════════════════════════════════════════

@st.cache_resource
def load_model():
    with open(MODEL_PATH, "rb") as f:
        return pickle.load(f)

@st.cache_data
def load_db_stats():
    conn = sqlite3.connect(DB_PATH)
    c    = conn.cursor()

    c.execute("SELECT COUNT(*) FROM tenders")
    total = c.fetchone()[0]

    c.execute("SELECT COUNT(*) FROM tenders WHERE base_amount>0 AND est_price>0")
    n_trainable = c.fetchone()[0]

    c.execute("SELECT COUNT(*) FROM tenders WHERE lower_rate IS NOT NULL AND lower_rate>0")
    n_lower = c.fetchone()[0]

    c.execute("SELECT COUNT(*) FROM reserve_prices")
    n_rp = c.fetchone()[0]

    # 전체 P_ratio 목록 (numpy로 통계 계산)
    c.execute("SELECT est_price/base_amount FROM tenders WHERE base_amount>0 AND est_price>0")
    ratios = [row[0] for row in c.fetchall() if row[0]]

    c.execute("""SELECT DISTINCT region FROM tenders
                 WHERE region IS NOT NULL AND region != ''
                 ORDER BY region""")
    regions = [row[0] for row in c.fetchall()]

    c.execute("""SELECT DISTINCT work_type FROM tenders
                 WHERE work_type IS NOT NULL AND work_type != ''
                 ORDER BY work_type""")
    work_types = [row[0] for row in c.fetchall()]

    # lower_rate 분포 (경기)
    c.execute("""SELECT lower_rate FROM tenders
                 WHERE lower_rate IS NOT NULL AND lower_rate>0
                 AND region LIKE '%경기%'
                 ORDER BY lower_rate""")
    lr_vals = [row[0] for row in c.fetchall()]

    # 학습에 실제 사용된 P_ratio 시계열
    c.execute("""SELECT open_datetime, est_price/base_amount as pr
                 FROM tenders
                 WHERE base_amount>0 AND est_price>0 AND region LIKE '%경기%'
                 ORDER BY open_datetime""")
    ts_rows = c.fetchall()

    conn.close()
    return dict(
        total=total, n_trainable=n_trainable, n_lower=n_lower, n_rp=n_rp,
        ratios=ratios, regions=regions, work_types=work_types,
        lr_vals=lr_vals, ts_rows=ts_rows,
    )


@st.cache_data
def load_bid_analysis():
    """투찰률 / gap / 참가업체수 분석 (API 없이 DB 내 opengCorpInfo 역산 데이터)."""
    conn = sqlite3.connect(DB_PATH)
    c    = conn.cursor()

    # 투찰률 = win_bid / est_price × 100
    c.execute("""
        SELECT CAST(win_bid AS REAL) / est_price * 100
        FROM tenders
        WHERE win_bid IS NOT NULL AND win_bid > 0
          AND est_price IS NOT NULL AND est_price > 0
    """)
    bid_rates = [row[0] for row in c.fetchall()
                 if row[0] is not None and 60 <= row[0] <= 100]

    # gap = 투찰률 − 낙찰하한율
    c.execute("""
        SELECT CAST(win_bid AS REAL) / est_price * 100 - lower_rate
        FROM tenders
        WHERE win_bid IS NOT NULL AND win_bid > 0
          AND est_price IS NOT NULL AND est_price > 0
          AND lower_rate IS NOT NULL AND lower_rate > 0
    """)
    gaps = [row[0] for row in c.fetchall()
            if row[0] is not None and -10 <= row[0] <= 20]

    # 참가업체수
    c.execute("""
        SELECT bidders_count FROM tenders
        WHERE bidders_count IS NOT NULL AND bidders_count > 0
    """)
    bidders = [row[0] for row in c.fetchall()]

    # 월별 투찰률 추이 (경기 지역)
    c.execute("""
        SELECT substr(open_datetime,1,7) AS ym,
               COUNT(*) AS cnt,
               AVG(CAST(win_bid AS REAL) / est_price * 100) AS avg_br,
               MIN(CAST(win_bid AS REAL) / est_price * 100) AS min_br,
               MAX(CAST(win_bid AS REAL) / est_price * 100) AS max_br
        FROM tenders
        WHERE win_bid > 0 AND est_price > 0 AND open_datetime IS NOT NULL
          AND region LIKE '%경기%'
          AND CAST(win_bid AS REAL) / est_price * 100 BETWEEN 60 AND 100
        GROUP BY ym
        ORDER BY ym
    """)
    monthly_br = c.fetchall()

    conn.close()
    return dict(bid_rates=bid_rates, gaps=gaps,
                bidders=bidders, monthly_br=monthly_br)


@st.cache_data
def load_trainable_detail():
    """학습 가능 데이터의 날짜 범위 및 월별 P_ratio 집계 반환."""
    conn = sqlite3.connect(DB_PATH)
    c    = conn.cursor()

    c.execute("""
        SELECT MIN(open_datetime), MAX(open_datetime), COUNT(*)
        FROM tenders WHERE base_amount>0 AND est_price>0
    """)
    mn, mx, tot = c.fetchone()

    c.execute("""
        SELECT substr(open_datetime,1,7) as ym,
               COUNT(*)                              as cnt,
               AVG(CAST(est_price AS REAL)/base_amount) as avg_pr,
               MIN(CAST(est_price AS REAL)/base_amount) as min_pr,
               MAX(CAST(est_price AS REAL)/base_amount) as max_pr
        FROM tenders
        WHERE base_amount>0 AND est_price>0 AND open_datetime IS NOT NULL
        GROUP BY ym
        ORDER BY ym
    """)
    monthly = c.fetchall()  # [(ym, cnt, avg_pr, min_pr, max_pr), ...]

    conn.close()
    return dict(min_dt=mn, max_dt=mx, total=tot, monthly=monthly)


def _recommend(notice: dict, bundle: dict) -> dict:
    """bundle 에서 직접 추론 (recommend.py 의존 없이)."""
    from features import build_feature_matrix, prepare_features
    from config   import MONTE_CARLO_SAMPLES, TARGET_INVALID_PROB, DEFAULT_TICK_UNIT
    import math

    row = {
        "notice_no": "LIVE", "notice_ord": "000",
        "notice_name": notice.get("notice_name", ""),
        "org_name":    notice.get("org_name", "__UNKNOWN__"),
        "region":      notice.get("region", "__UNKNOWN__"),
        "work_type":   notice.get("work_type", "__UNKNOWN__"),
        "base_amount": float(notice["base_amount"]),
        "open_datetime": notice.get("open_datetime", ""),
        "est_price":   float(notice["base_amount"]),   # dummy
        "win_bid":     None, "second_bid": None,
        "bidders_count": None, "lower_rate": None,
    }
    df  = prepare_features(pd.DataFrame([row]), for_training=False)
    X   = build_feature_matrix(df, bundle["encoders"], fit=False)

    preds = {q: float(m.predict(X)[0]) for q, m in bundle["models"].items()}
    qs    = sorted(preds)
    q20   = preds.get(0.2, preds[qs[0]])
    q50   = preds.get(0.5, preds[qs[len(qs)//2]])
    q80   = preds.get(0.8, preds[qs[-1]])
    q20, q80 = min(q20, q50), max(q50, q80)

    sm          = bundle["safety_margin"]
    ba          = float(notice["base_amount"])
    lower_rate  = float(notice["lower_rate"]) / 100.0
    p_hat_adj   = (q50 + sm) * ba

    # Monte Carlo
    rng      = np.random.default_rng(42)
    n_mc     = MONTE_CARLO_SAMPLES
    p_samp   = rng.triangular(min(q20,q50), q50, max(q50,q80), n_mc)
    p_sim    = p_samp * ba
    max_d    = max(p_hat_adj * 0.01, 1_000_000)
    deltas   = np.linspace(0, max_d, 500)

    best_d = max_d; best_pv = 0.0
    best_below = 1.0; best_above = 0.0
    for d in deltas:
        bid_c = lower_rate * p_hat_adj + d
        ll    = lower_rate * p_sim
        valid = (bid_c >= ll) & (bid_c <= p_sim)
        pv    = float(np.mean(valid))
        if pv >= (1 - TARGET_INVALID_PROB):
            best_d = d; best_pv = pv
            best_below = float(np.mean(bid_c < ll))
            best_above = float(np.mean(bid_c > p_sim))
            break

    tick         = DEFAULT_TICK_UNIT
    bid_raw      = lower_rate * p_hat_adj + best_d
    bid_min      = int(math.ceil(lower_rate * p_hat_adj / (tick or 1)) * (tick or 1)) + (tick or 1)
    bid_rec      = max(int(math.ceil(bid_raw / (tick or 1)) * (tick or 1)), bid_min)
    bid_rec      = min(bid_rec, int(p_hat_adj))
    bid_rate     = bid_rec / p_hat_adj * 100 if p_hat_adj > 0 else 0.0

    return dict(
        q20=q20, q50=q50, q80=q80, sm=sm,
        p_hat_adj=p_hat_adj, lower_limit=lower_rate * p_hat_adj,
        bid_recommended=bid_rec, bid_rate=bid_rate,
        mc_valid=best_pv, mc_below=best_below, mc_above=best_above,
        best_delta=best_d, p_sim=p_sim, p_samp=p_samp,
        lower_rate=lower_rate, base_amount=ba,
    )


# ══════════════════════════════════════════════════════════════════════════════
# 사이드바 – 모델 정보
# ══════════════════════════════════════════════════════════════════════════════

with st.sidebar:
    st.title("🏗️ 입찰가 추천 엔진")
    st.caption("나라장터 공사 분위수 회귀 모델")
    st.divider()

    if not Path(MODEL_PATH).exists():
        st.error("모델 파일 없음: `g2b_model.pkl`\n\n`python main.py train` 실행 후 재시작하세요.")
        st.stop()

    bundle = load_model()
    stats  = bundle["train_stats"]
    db     = load_db_stats()

    st.subheader("📊 현재 모델")
    col1, col2 = st.columns(2)
    col1.metric("학습 샘플", f"{stats['n_train']:,}")
    col2.metric("검증 샘플", f"{stats['n_test']:,}")
    col1.metric("MAE", f"{stats['test_mae']:.5f}")
    col2.metric("RMSE", f"{stats['test_rmse']:.5f}")
    st.metric("모의 유효율", f"{stats['sim_valid_rate']*100:.1f} %",
              delta=f"하한미달 {stats['sim_inv_below']*100:.1f}%",
              delta_color="inverse")

    train_date = bundle.get("train_date","?")[:10]
    st.caption(f"학습일: {train_date}")
    fr = bundle.get("filter_regions") or ["전체"]
    st.caption(f"지역 필터: {', '.join(fr)}")
    ds = bundle.get("date_start"); de = bundle.get("date_end")
    if ds or de:
        st.caption(f"기간: {ds or '?'} ~ {de or '?'}")

    st.divider()
    st.subheader("🗄️ DB 현황")
    st.metric("총 공고", f"{db['total']:,}")
    st.metric("예정가격 보유", f"{db['n_trainable']:,}")
    st.metric("예비가격 레코드", f"{db['n_rp']:,}")
    st.metric("낙찰하한율 보유", f"{db['n_lower']:,}")


# ══════════════════════════════════════════════════════════════════════════════
# 탭 레이아웃
# ══════════════════════════════════════════════════════════════════════════════

tab_monitor, tab_rec, tab_model, tab_data, tab_retrain, tab_mybids = st.tabs([
    "🔔 공고 모니터링",
    "🎯 입찰가 추천",
    "📐 모델 수식 & 성능",
    "📈 학습 데이터 분석",
    "⚙️ 기간별 재학습",
    "📋 내 입찰 이력",
])


# ──────────────────────────────────────────────────────────────────────────────
# TAB 0 : 공고 모니터링
# ──────────────────────────────────────────────────────────────────────────────

with tab_monitor:
    st.header("🔔 나라장터 공고 모니터링")
    st.caption("설정한 지역·업종 조건에 맞는 신규 공고를 크롤링하여 입찰 기한 순으로 보여줍니다.")

    # ── 캐시 자동 복원 (24h) ────────────────────────────────────────────────
    if "mon_notices" not in st.session_state:
        try:
            import json as _json
            _cp = Path(CRAWL_CACHE_PATH)
            if _cp.exists():
                _cache = _json.loads(_cp.read_text(encoding="utf-8"))
                _age_sec = datetime.now().timestamp() - float(_cache.get("ts", 0))
                if _age_sec < CRAWL_CACHE_TTL:
                    # openg_dt 재파싱 (datetime은 JSON 직렬화 불가로 제거 후 복원)
                    for _cn in _cache.get("notices", []):
                        _cn["openg_dt"] = _parse_g2b_dt(_cn.get("open_datetime", ""))
                    st.session_state["mon_notices"] = _cache["notices"]
                    _cache_age_h = int(_age_sec // 3600)
                    _cache_age_m = int((_age_sec % 3600) // 60)
                    st.info(
                        f"💾 저장된 목록 복원 ({_cache_age_h}시간 {_cache_age_m}분 전 크롤링, "
                        f"{len(_cache['notices'])}건). '공고 크롤링' 버튼으로 갱신 가능.",
                        icon="📂",
                    )
        except Exception:
            pass  # 캐시 오류 시 무시

    # ── 공고번호 직접 조회 ────────────────────────────────────────────────────
    with st.expander("🔎 공고번호 직접 조회 (R26BK... 형식 포함)", expanded=True):
        direct_col1, direct_col2 = st.columns([4, 1])
        with direct_col1:
            direct_nos_input = st.text_area(
                "공고번호 입력 (줄바꿈 또는 쉼표로 구분, '-000' 차수 포함 가능)",
                placeholder="R26BK01359096-000\nR26BK01351885-000\n또는 20250901234",
                height=80,
                help="나라장터 사이트에 표시된 공고번호를 그대로 입력하세요",
            )
        with direct_col2:
            st.markdown("<div style='padding-top:28px'></div>", unsafe_allow_html=True)
            direct_lookup_btn = st.button(
                "🔍 조회",
                use_container_width=True,
                type="primary",
                key="direct_lookup_btn",
            )

        if direct_lookup_btn and direct_nos_input.strip():
            # 쉼표·줄바꿈으로 분리
            raw_list = [
                x.strip()
                for x in direct_nos_input.replace(",", "\n").splitlines()
                if x.strip()
            ]
            with st.spinner(f"{len(raw_list)}건 직접 조회 중 …"):
                try:
                    found_notices = _lookup_notices_by_no(raw_list)
                    # 기존 크롤링 결과에 병합 (중복 제거)
                    existing = st.session_state.get("mon_notices", [])
                    existing_nos = {n["notice_no"] for n in existing}
                    added = 0
                    for n in found_notices:
                        if n["notice_no"] not in existing_nos:
                            existing.append(n)
                            added += 1
                        else:
                            # 기존 항목 갱신
                            for i, e in enumerate(existing):
                                if e["notice_no"] == n["notice_no"]:
                                    existing[i] = n
                                    break
                    st.session_state["mon_notices"] = existing
                    ok = [n for n in found_notices if n.get("_found")]
                    fail = [n for n in found_notices if not n.get("_found")]
                    if ok:
                        soeok_nos = [n['notice_no'] for n in ok if "소액수의" in n.get("bid_method", "")]
                        msg = f"✅ {len(ok)}건 조회 성공: {', '.join(n['notice_no'] for n in ok)}"
                        st.success(msg)
                        if soeok_nos:
                            st.info(f"ℹ️ **소액수의견적** 공고 포함 ({', '.join(soeok_nos)}): AI 추천 모델은 복수예가 방식에 최적화되어 있어 참고용으로만 활용하세요.")
                    if fail:
                        st.warning(
                            f"⚠️ {len(fail)}건 API에서 찾을 수 없음: "
                            f"{', '.join(n['notice_no'] for n in fail)}\n\n"
                            "공고번호 형식이 다르거나, 공사 이외의 입찰 유형일 수 있습니다."
                        )
                except Exception as _de:
                    st.error(f"❌ 직접 조회 오류: {_de}")

    st.divider()

    # ── 크롤링 설정 ──────────────────────────────────────────────────────────
    cm1, cm2, cm3 = st.columns([2, 2, 1])
    with cm1:
        mon_regions = st.multiselect(
            "지역 키워드",
            options=["경기도 광주시", "경기", "광주시", "서울", "인천", "수원시", "성남시", "용인시"],
            default=["경기도 광주시", "경기"],
            help="공사현장 지역 또는 발주기관명에 포함될 키워드",
        )
    with cm2:
        mon_work_types = st.multiselect(
            "업종제한사항",
            options=["조경식재", "조경식재ㆍ시설물공사업", "조경", "조경시설물", "토목", "건축", "도로", "공원"],
            default=["조경식재"],
            help="주공종(mainCnsttyNm) 또는 업종공유율(cnsttyAccotShreRateList)에 포함될 키워드.\n'조경식재' = 조경식재ㆍ시설물공사업(4993) 전용 필터.\n비워두면 모든 업종 검색.",
        )
        mon_include_unknown_wt = st.checkbox(
            "업종 미기재 공고 포함",
            value=False,
            help="API에서 업종정보를 제공하지 않는 공고(약 70%)도 포함합니다.\n"
                 "나라장터 상세페이지에서 업종을 직접 확인해야 합니다.",
        )
        mon_accessible_only = st.checkbox(
            "✅ 우리 지역 참가가능 공고만",
            value=True,
            help="지역제한(Y) 공고 중 '경기도 광주시' 소재 업체가 참가 불가능한 공고를 제외합니다.\n"
                 "• 지역제한없음(N) → 항상 포함\n"
                 "• 지역제한Y + 현장이 '경기도'(도 전체) → 포함\n"
                 "• 지역제한Y + 현장이 '경기도 광주시' → 포함\n"
                 "• 지역제한Y + 현장이 타 시/군(수원시, 용인시 등) → 제외",
        )
    with cm3:
        mon_days_back = st.number_input(
            "조회 기간 (일)",
            min_value=7, max_value=180, value=14, step=7,
            help="오늘로부터 소급 조회할 일수 (14일 권장 ~30초, 30일 ~90초, 길수록 느려짐)",
        )

    c_crawl, c_result_chk = st.columns(2)

    with c_crawl:
        crawl_btn = st.button(
            "🔍  공고 크롤링",
            type="primary",
            use_container_width=True,
            help="나라장터 OpenAPI를 호출하여 최신 공고를 가져옵니다",
        )

    with c_result_chk:
        result_chk_btn = st.button(
            "📊  내 투찰 결과 확인",
            use_container_width=True,
            help="my_bids 중 개찰일이 지난 pending 건들의 결과를 API로 조회합니다",
        )

    # ── 크롤링 실행 ──────────────────────────────────────────────────────────
    if crawl_btn:
        _crawl_live_notices.clear()   # 캐시 클리어 → 강제 갱신
        with st.spinner(f"나라장터 API 호출 중 … ({mon_days_back}일 기준 약 {max(15, mon_days_back*3)}초 소요)"):
            try:
                notices = _crawl_live_notices(
                    tuple(mon_regions),
                    tuple(mon_work_types),
                    days_back=mon_days_back,
                    include_unknown_wt=mon_include_unknown_wt,
                    accessible_only=mon_accessible_only,
                    my_region="경기도 광주시",
                )
                st.session_state["mon_notices"] = notices
                st.session_state["mon_filter_regions"] = mon_regions
                st.session_state["mon_filter_wt"] = mon_work_types
                st.success(f"✅ {len(notices)}건 공고 조회 완료")
                # ── 캐시 파일 저장 (24h 유지) ───────────────────────────────
                try:
                    import json as _json
                    _save_notices = []
                    for _n in notices:
                        _nd = dict(_n)
                        _nd.pop("openg_dt", None)  # datetime → 제거 후 로드 시 재파싱
                        _save_notices.append(_nd)
                    Path(CRAWL_CACHE_PATH).write_text(
                        _json.dumps(
                            {"ts": datetime.now().timestamp(), "notices": _save_notices},
                            ensure_ascii=False,
                        ),
                        encoding="utf-8",
                    )
                except Exception:
                    pass  # 저장 실패 시 무시 (기능에 영향 없음)
            except Exception as _e:
                st.error(f"❌ 크롤링 오류: {_e}")

    # ── 결과 확인 실행 ────────────────────────────────────────────────────────
    if result_chk_btn:
        _conn_rc = get_connection(DB_PATH)
        pending = get_pending_my_bids(_conn_rc)
        _conn_rc.close()

        if not pending:
            st.info("현재 개찰일이 지난 pending 투찰이 없습니다.")
        else:
            with st.spinner(f"{len(pending)}건 개찰결과 확인 중 …"):
                try:
                    results = _check_openg_results(pending)
                    updated = 0
                    _conn_up = get_connection(DB_PATH)
                    for bid in pending:
                        r = results.get(bid["notice_no"])
                        if r:
                            # 내 투찰가가 낙찰가보다 낮으면 → 가능성이 없음(lost)
                            # 낙찰정보 없이 progress만 있을 수 있음
                            prog = r.get("progress", "")
                            if "낙찰" in prog or "완료" in prog:
                                my_amt = bid.get("my_bid_amount") or 0
                                win_amt = r.get("win_bid")
                                is_win = 1 if (win_amt and abs(my_amt - win_amt) < 10000) else 0
                                status = "won" if is_win else "lost"
                            elif "유찰" in prog:
                                status = "invalid"
                            else:
                                status = "lost"
                            update_my_bid_result(
                                _conn_up, bid["notice_no"],
                                status=status,
                                actual_win_amt=r.get("win_bid"),
                                is_my_win=1 if status == "won" else 0,
                            )
                            updated += 1
                    _conn_up.commit()
                    _conn_up.close()
                    if updated:
                        st.success(f"✅ {updated}건 결과 업데이트 완료")
                    else:
                        st.info("아직 결과를 가져올 수 없는 공고가 있거나, 모두 이미 처리되었습니다.")
                except Exception as _e2:
                    st.error(f"❌ 결과 확인 오류: {_e2}")

    # ── 공고 목록 표시 ────────────────────────────────────────────────────────
    mon_notices = st.session_state.get("mon_notices", [])

    if not mon_notices:
        st.info("👆 '공고 크롤링' 버튼을 눌러 최신 공고를 불러오세요.")
    else:
        st.divider()

        # ── 검색창 + 지역 필터 ────────────────────────────────────────────────
        _fs_col1, _fs_col2 = st.columns([2, 3])
        with _fs_col1:
            search_q = st.text_input(
                "🔎 결과 내 검색",
                placeholder="공고명, 기관명, 공고번호, 업종…",
                key="mon_search_q",
            )
        with _fs_col2:
            # 공고에서 지역 목록 추출 (시/군 단위, 건수 포함)
            from collections import Counter
            def _extract_city(region_str: str) -> str:
                """'경기도 광주시' → '광주시',  '서울특별시 강남구' → '강남구',  단어 1개면 그대로"""
                parts = (region_str or "기타").strip().split()
                return parts[1] if len(parts) >= 2 else (parts[0] if parts else "기타")
            _region_counts = Counter(
                _extract_city(n.get("region") or "기타")
                for n in mon_notices
            )
            # 건수 내림차순 옵션 목록
            _region_options = [f"{r} ({c}건)" for r, c in _region_counts.most_common()]
            sel_regions = st.multiselect(
                "📍 지역 필터",
                options=_region_options,
                default=[],
                placeholder="시/군 선택 → 해당 공고만 표시",
                key="mon_region_filter",
            )
            # 선택된 지역 키워드 (괄호 앞 부분만)
            _sel_region_kws = [r.split(" (")[0] for r in sel_regions]

        # 필터 적용 (검색어 + 지역 AND 조건)
        filtered_notices = mon_notices
        if _sel_region_kws:
            filtered_notices = [
                n for n in filtered_notices
                if any(kw in (n.get("region") or "") for kw in _sel_region_kws)
            ]
        if search_q.strip():
            _q = search_q.strip().lower()
            filtered_notices = [
                n for n in filtered_notices
                if _q in (n.get("notice_name") or "").lower()
                or _q in (n.get("org_name")    or "").lower()
                or _q in (n.get("notice_no")   or "").lower()
                or _q in (n.get("region")       or "").lower()
                or _q in (n.get("work_type")    or "").lower()
            ]

        total_cnt    = len(mon_notices)
        filtered_cnt = len(filtered_notices)
        _filter_active = search_q.strip() or _sel_region_kws
        _hdr_col, _dl_col = st.columns([5, 1])
        with _hdr_col:
            if _filter_active:
                st.subheader(f"📋 공고 목록 ({filtered_cnt}건 / 전체 {total_cnt}건)")
            else:
                st.subheader(f"📋 공고 목록 ({total_cnt}건)")
        with _dl_col:
            import io as _io
            _df_dl = pd.DataFrame([{
                "공고번호":       n.get("notice_no", ""),
                "공고명":         n.get("notice_name", ""),
                "발주기관":       n.get("org_name", ""),
                "지역":           n.get("region", ""),
                "업종제한사항":   n.get("work_type_disp") or n.get("work_type") or "",
                "기초/예정금액(원)": n.get("base_amount"),
                "하한율(%)":      n.get("lower_rate"),
                "입찰마감":       n.get("bid_deadline", ""),
                "개찰일시":       n.get("open_datetime", ""),
                "상세URL":        n.get("detail_url", ""),
            } for n in filtered_notices])
            _buf = _io.BytesIO()
            _df_dl.to_excel(_buf, index=False, engine="openpyxl")
            st.download_button(
                "📥 엑셀",
                data=_buf.getvalue(),
                file_name=f"g2b_{date_cls.today()}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )

        # 내 기등록 공고번호 목록
        _conn_mn = get_connection(DB_PATH)
        _my_bids_map = {b["notice_no"]: b for b in get_my_bids(_conn_mn)}
        _conn_mn.close()

        if _filter_active and filtered_cnt == 0:
            st.warning("조건에 해당하는 공고가 없습니다.")

        for idx, notice in enumerate(filtered_notices):
            openg_dt  = notice.get("openg_dt")
            days_left = _days_until(openg_dt)
            ba        = notice.get("base_amount")
            lr        = notice.get("lower_rate")
            already   = notice["notice_no"] in _my_bids_map

            # D-day 뱃지
            if days_left is None:
                badge = "⬜ D-?"
                badge_color = "#888"
            elif days_left <= 3:
                badge = f"🔴 D-{days_left}"
                badge_color = "#c62828"
            elif days_left <= 7:
                badge = f"🟠 D-{days_left}"
                badge_color = "#e65100"
            else:
                badge = f"🟢 D-{days_left}"
                badge_color = "#2e7d32"

            with st.container():
                # 소액수의견적 여부 확인
                bid_method = notice.get("bid_method", "")
                is_soeok = "소액수의" in bid_method
                detail_url = notice.get("detail_url", "")

                row_cols = st.columns([0.5, 4, 2.2, 0.9, 1.5, 1.5])

                with row_cols[0]:
                    st.markdown(
                        f"<div style='font-size:1.1rem;font-weight:700;"
                        f"color:{badge_color};padding-top:6px'>{badge}</div>",
                        unsafe_allow_html=True,
                    )

                with row_cols[1]:
                    # 소액수의견적 뱃지
                    soeok_tag = (
                        "<span style='background:#fff3e0;color:#e65100;border:1px solid #ffb74d;"
                        "border-radius:4px;padding:1px 6px;font-size:0.75rem;margin-left:6px'>"
                        "소액수의</span>"
                    ) if is_soeok else ""
                    # 지역제한 뱃지
                    _crl = notice.get("corp_rgn_lmt_yn", "N")
                    rgn_lmt_tag = (
                        "<span style='background:#e8f5e9;color:#2e7d32;border:1px solid #81c784;"
                        "border-radius:4px;padding:1px 6px;font-size:0.75rem;margin-left:6px'>"
                        "지역제한없음</span>"
                    ) if _crl == "N" else (
                        "<span style='background:#fff8e1;color:#f57f17;border:1px solid #ffca28;"
                        "border-radius:4px;padding:1px 6px;font-size:0.75rem;margin-left:6px'>"
                        "지역제한</span>"
                    )
                    # 상세보기 링크
                    link_tag = (
                        f" <a href='{detail_url}' target='_blank' "
                        f"style='font-size:0.75rem;color:#1976d2'>🔗 상세보기</a>"
                    ) if detail_url else ""
                    _wt_disp = notice.get("work_type_disp") or notice.get("work_type") or "업종 미기재"
                    st.markdown(
                        f"**{notice.get('notice_name', '공고명 없음')}**{soeok_tag}{rgn_lmt_tag}{link_tag}  \n"
                        f"<span style='color:#555;font-size:0.82rem'>"
                        f"📍 {notice.get('region', '-')} &nbsp;|&nbsp; "
                        f"🏢 {notice.get('org_name', '-')} &nbsp;|&nbsp; "
                        f"🔧 {_wt_disp}</span>",
                        unsafe_allow_html=True,
                    )
                    st.caption(
                        f"공고번호: {notice['notice_no']} &nbsp;|&nbsp; "
                        f"개찰: {notice.get('open_datetime', '-')}"
                    )

                with row_cols[2]:
                    if ba:
                        amt_lbl = "예정가격" if is_soeok else "기초금액"
                        st.metric(amt_lbl, f"{int(ba):,}원")
                    else:
                        st.caption("금액 미확인")

                with row_cols[3]:
                    if lr:
                        st.metric("하한율", f"{lr:.3f}%")
                    else:
                        st.caption("하한율 미확인")

                with row_cols[4]:
                    if already:
                        my_b = _my_bids_map[notice["notice_no"]]
                        status_labels = {
                            "pending": "⏳ 대기중",
                            "won": "🏆 낙찰",
                            "lost": "❌ 미낙찰",
                            "invalid": "⚠️ 유찰",
                        }
                        st.markdown(
                            f"<div style='color:#1565c0;font-size:0.85rem;"
                            f"padding-top:8px'>"
                            f"✅ 투찰등록<br>{status_labels.get(my_b['status'], my_b['status'])}</div>",
                            unsafe_allow_html=True,
                        )
                    else:
                        st.caption("")

                with row_cols[5]:
                    _nno = notice["notice_no"]
                    _res_key = f"mon_res_{_nno}"
                    _btn_label = "📊 결과 닫기" if _res_key in st.session_state else "🎯 분석하기"
                    if st.button(
                        _btn_label,
                        key=f"mon_analyze_{_nno}",
                        use_container_width=True,
                        type="primary" if _res_key in st.session_state else "secondary",
                    ):
                        if _res_key in st.session_state:
                            # 결과 토글 닫기
                            del st.session_state[_res_key]
                            st.session_state.pop(f"mon_confirm_{_nno}", None)
                            st.rerun()
                        else:
                            # 즉시 분석 실행
                            _notice_input = {
                                "notice_name":   notice.get("notice_name", ""),
                                "base_amount":   float(notice.get("base_amount") or 350_000_000),
                                "lower_rate":    notice.get("lower_rate") or 89.745,
                                "region":        notice.get("region", ""),
                                "work_type":     notice.get("work_type", ""),
                                "org_name":      notice.get("org_name", ""),
                                "open_datetime": notice.get("open_datetime", ""),
                            }
                            try:
                                _res_val = _recommend(_notice_input, bundle)
                                st.session_state[_res_key] = _res_val
                            except Exception as _re:
                                st.error(f"분석 오류: {_re}")

            # ── 인라인 분석 결과 + 저장 확인창 ─────────────────────────────
            _nno     = notice["notice_no"]
            _res_key = f"mon_res_{_nno}"
            _conf_key = f"mon_confirm_{_nno}"

            if _res_key in st.session_state:
                _res = st.session_state[_res_key]
                bid_rec  = _res["bid_recommended"]
                p_hat    = _res["p_hat_adj"]
                mc_valid = _res["mc_valid"] * 100

                with st.container():
                    st.markdown(
                        "<div style='background:#f0f4ff;border-left:4px solid #1976d2;"
                        "border-radius:6px;padding:12px 16px;margin:6px 0'>",
                        unsafe_allow_html=True,
                    )
                    _rc = st.columns([2, 2, 2, 3])
                    _rc[0].metric("★ 추천 투찰가", f"{bid_rec/1e6:.3f}M원")
                    _rc[1].metric("예정가격 추정", f"{p_hat/1e6:.3f}M원")
                    _rc[2].metric("MC 유효확률", f"{mc_valid:.1f}%",
                                  delta="양호" if mc_valid >= 80 else "⚠주의",
                                  delta_color="normal" if mc_valid >= 80 else "inverse")
                    with _rc[3]:
                        if st.button("✅ 내 입찰목록에 추가",
                                     key=f"mon_add_{_nno}", type="primary",
                                     use_container_width=True):
                            st.session_state[_conf_key] = True
                    st.markdown("</div>", unsafe_allow_html=True)

                # 확인창 (추가 버튼 클릭 후)
                if st.session_state.get(_conf_key):
                    with st.form(key=f"mon_form_{_nno}"):
                        st.markdown("**📋 투찰 등록 확인**")
                        _fc1, _fc2 = st.columns(2)
                        with _fc1:
                            _form_no  = st.text_input("공고번호", value=_nno)
                            _form_amt = st.number_input(
                                "투찰금액 (원)",
                                value=int(bid_rec), min_value=1_000_000,
                                max_value=50_000_000_000, step=1_000, format="%d",
                            )
                        with _fc2:
                            _form_ddl  = st.text_input(
                                "입찰마감",
                                value=notice.get("bid_deadline", ""),
                            )
                            _form_memo = st.text_input("메모", placeholder="자유 메모")
                        _fsub_col, _fcancel_col = st.columns(2)
                        _form_submit = _fsub_col.form_submit_button(
                            "💾 저장", type="primary", use_container_width=True)
                        _form_cancel = _fcancel_col.form_submit_button(
                            "취소", use_container_width=True)

                        if _form_submit:
                            if not _form_no.strip():
                                st.error("공고번호를 입력하세요.")
                            else:
                                try:
                                    _rec = {
                                        "notice_no":      _form_no.strip(),
                                        "notice_name":    notice.get("notice_name", ""),
                                        "org_name":       notice.get("org_name", ""),
                                        "region":         notice.get("region", ""),
                                        "work_type":      notice.get("work_type", ""),
                                        "base_amount":    float(notice.get("base_amount") or 0),
                                        "lower_rate":     float(notice.get("lower_rate") or 89.745),
                                        "bid_deadline":   _form_ddl.strip() or None,
                                        "open_datetime":  notice.get("open_datetime", ""),
                                        "my_bid_amount":  float(_form_amt),
                                        "my_bid_rate":    float(_form_amt) / p_hat * 100 if p_hat > 0 else None,
                                        "recommended_amt": float(bid_rec),
                                        "mc_valid_pct":   float(mc_valid),
                                        "status":         "pending",
                                        "memo":           _form_memo.strip() or None,
                                    }
                                    _conn_s = get_connection(DB_PATH)
                                    upsert_my_bid(_conn_s, _rec)
                                    _conn_s.commit()
                                    _conn_s.close()
                                    st.success(f"✅ **{_form_no.strip()}** 내 입찰목록에 저장됐습니다!")
                                    st.session_state.pop(_conf_key, None)
                                    st.session_state.pop(_res_key, None)
                                    st.rerun()
                                except Exception as _se:
                                    st.error(f"❌ 저장 오류: {_se}")
                        if _form_cancel:
                            st.session_state.pop(_conf_key, None)
                            st.rerun()

            st.divider()

        # ── 테이블 뷰 (전체 목록) ─────────────────────────────────────────────
        with st.expander("📄 테이블로 보기 (전체 목록)"):
            tbl_df = pd.DataFrame([{
                "공고번호":    n["notice_no"],
                "공고명":      n.get("notice_name", ""),
                "기관":        n.get("org_name", ""),
                "지역":        n.get("region", ""),
                "업종":        n.get("work_type", ""),
                "기초금액(만원)": int(n["base_amount"] / 10000) if n.get("base_amount") else None,
                "하한율(%)":   n.get("lower_rate"),
                "개찰예정":    n.get("open_datetime", ""),
                "투찰등록":    "✅" if n["notice_no"] in _my_bids_map else "",
            } for n in mon_notices])
            st.dataframe(tbl_df, use_container_width=True, hide_index=True)


# ──────────────────────────────────────────────────────────────────────────────
# TAB 1 : 입찰가 추천
# ──────────────────────────────────────────────────────────────────────────────

with tab_rec:
    # ── 자동 입력 처리 ──────────────────────────────────────────────────────
    _af_gen  = st.session_state.get("_af_gen", 0)
    _af_data = st.session_state.get("_af_data", {})

    if _af_data:
        st.info(
            f"🔔 **공고 모니터링**에서 선택된 공고가 자동 입력되었습니다.  \n"
            f"공고명: {_af_data.get('notice_name', '-')}  |  "
            f"공고번호: {_af_data.get('notice_no', '-')}",
            icon="🎯",
        )

    st.header("공고 정보 입력")

    c1, c2 = st.columns([1, 1], gap="large")

    with c1:
        notice_no_inp = st.text_input(
            "공고번호",
            value=_af_data.get("notice_no", ""),
            placeholder="예: R26BK01360650 (선택)",
            help="나라장터 공고번호. 입력하면 투찰 등록 시 자동 반영됩니다.",
            key=f"inp_notice_no_{_af_gen}",
        )

        notice_name = st.text_input(
            "공고명",
            value=_af_data.get("notice_name", "경기도 광주시 도시공원 조경시설물 설치 공사"),
            placeholder="공고명 (선택)",
            key=f"inp_notice_name_{_af_gen}",
        )

        base_amount = st.number_input(
            "기초금액 (원) ★ 필수",
            min_value=1_000_000, max_value=50_000_000_000,
            value=int(_af_data.get("base_amount") or 350_000_000),
            step=1_000_000,
            format="%d",
            help="나라장터 공고문의 기초금액",
            key=f"inp_base_amount_{_af_gen}",
        )
        base_amount = int(base_amount)

        lower_rate = st.number_input(
            "낙찰하한율 (%) ★ 필수",
            min_value=60.0, max_value=100.0,
            value=float(_af_data.get("lower_rate") or 89.745),
            step=0.001, format="%.3f",
            help="공고문의 낙찰하한율 (예: 87.745)",
            key=f"inp_lower_rate_{_af_gen}",
        )

    with c2:
        _af_region_val = _af_data.get("region", "")
        _region_options = ["(직접입력)"] + db["regions"]
        _region_index = 0
        if _af_region_val and _af_region_val in db["regions"]:
            _region_index = db["regions"].index(_af_region_val) + 1
        elif "경기도 광주시" in db["regions"]:
            _region_index = db["regions"].index("경기도 광주시") + 1

        region = st.selectbox(
            "공사 현장 지역",
            options=_region_options,
            index=_region_index,
            help="직접 입력 선택 시 아래 텍스트박스 사용",
            key=f"inp_region_{_af_gen}",
        )
        if region == "(직접입력)":
            region = st.text_input(
                "지역 직접입력",
                value=_af_region_val or "경기",
                key=f"inp_region_text_{_af_gen}",
            )

        _af_wt_val = _af_data.get("work_type", "")
        _wt_options = ["(직접입력)"] + db["work_types"]
        _wt_index = 0
        if _af_wt_val and _af_wt_val in db["work_types"]:
            _wt_index = db["work_types"].index(_af_wt_val) + 1
        elif "조경식재ㆍ시설물공사업" in db["work_types"]:
            _wt_index = db["work_types"].index("조경식재ㆍ시설물공사업") + 1

        work_type = st.selectbox(
            "주공종 (업종)",
            options=_wt_options,
            index=_wt_index,
            help="직접 입력 선택 시 아래 텍스트박스 사용",
            key=f"inp_work_type_{_af_gen}",
        )
        if work_type == "(직접입력)":
            work_type = st.text_input(
                "업종 직접입력",
                value=_af_wt_val or "",
                key=f"inp_work_type_text_{_af_gen}",
            )

        org_name = st.text_input(
            "발주기관명",
            value=_af_data.get("org_name", "경기도 광주시"),
            placeholder="예: 경기도 수원시",
            key=f"inp_org_name_{_af_gen}",
        )

        _af_open_str = _af_data.get("open_datetime", "")
        _af_open_dt  = _parse_g2b_dt(_af_open_str)
        _default_open_dt = (
            _af_open_dt.date() if _af_open_dt
            else datetime(2025, 9, 10).date()
        )
        open_dt = st.date_input(
            "개찰 예정일",
            value=_default_open_dt,
            key=f"inp_open_dt_{_af_gen}",
        )

    _rec_btn_cols = st.columns([4, 1])
    with _rec_btn_cols[0]:
        run_btn = st.button("🔍 추천 입찰가 계산", type="primary",
                            use_container_width=True)
    with _rec_btn_cols[1]:
        if st.button("🗑️ 결과 초기화", use_container_width=True,
                     help="추천 결과와 등록 폼을 지웁니다"):
            st.session_state.pop("rec_res", None)
            st.session_state.pop("rec_saved_ok", None)
            st.rerun()

    st.divider()

    # 계산 버튼 클릭 시 → session_state에 저장 (리런 후에도 결과 유지)
    if run_btn:
        notice = {
            "notice_name":   notice_name,
            "base_amount":   base_amount,
            "lower_rate":    lower_rate,
            "region":        region,
            "work_type":     work_type if work_type != "(직접입력)" else "",
            "org_name":      org_name,
            "open_datetime": str(open_dt) + " 11:00:00",
        }
        with st.spinner("Monte Carlo 시뮬레이션 실행 중 …"):
            st.session_state["rec_res"] = _recommend(notice, bundle)
        st.session_state.pop("rec_saved_ok", None)  # 이전 성공 메시지 초기화

    # 저장 성공 메시지 (리런 후에도 유지)
    if st.session_state.get("rec_saved_ok"):
        st.success(st.session_state["rec_saved_ok"])

    if "rec_res" not in st.session_state:
        st.info("위에서 공고 정보를 입력하고 '추천 입찰가 계산' 버튼을 누르세요.")
    else:
        res = st.session_state["rec_res"]

        # ── 결과 헤더 ──────────────────────────────────────────────────────
        st.subheader("📋 추천 결과")

        c_bid, c_est, c_lower = st.columns(3)
        with c_bid:
            st.markdown('<div class="result-label">★ 추천 투찰가</div>', unsafe_allow_html=True)
            st.markdown(f'<div class="result-bid">{res["bid_recommended"]:,.0f} 원</div>',
                        unsafe_allow_html=True)
            st.caption(f"투찰률 {res['bid_rate']:.4f} %")
        with c_est:
            st.metric("예정가격 추정 (P̂_adj)",
                      f"{res['p_hat_adj']:,.0f} 원",
                      delta=f"+{(res['p_hat_adj']/base_amount-1)*100:.3f}% vs 기초금액")
        with c_lower:
            st.metric("하한금액 추정",
                      f"{res['lower_limit']:,.0f} 원",
                      delta=f"{lower_rate:.3f}% × P̂_adj")

        st.divider()

        # ── P_ratio 분위수 ─────────────────────────────────────────────────
        c_q, c_mc = st.columns(2)

        with c_q:
            st.subheader("P_ratio 예측 분위수")
            q_df = pd.DataFrame({
                "분위수": ["Q0.2", "Q0.5 (중앙)", "Q0.8"],
                "P_ratio": [res["q20"], res["q50"], res["q80"]],
                "예정가격 추정 (원)": [
                    res["q20"] * base_amount,
                    res["q50"] * base_amount,
                    res["q80"] * base_amount,
                ],
            })
            st.dataframe(q_df.style.format({
                "P_ratio": "{:.5f}",
                "예정가격 추정 (원)": "{:,.0f}",
            }), use_container_width=True, hide_index=True)
            st.caption(f"안전마진 δ_s = +{res['sm']:.6f}  →  "
                       f"P̂_adj = (Q50 + δ_s) × 기초금액")

        with c_mc:
            st.subheader("Monte Carlo 리스크")
            mc_valid = res["mc_valid"] * 100
            mc_below = res["mc_below"] * 100
            mc_above = res["mc_above"] * 100

            gauge = go.Figure(go.Indicator(
                mode="gauge+number",
                value=mc_valid,
                domain={"x": [0, 1], "y": [0, 1]},
                title={"text": "유효 투찰 확률 (%)"},
                number={"suffix": "%", "font": {"size": 36}},
                gauge={
                    "axis": {"range": [0, 100]},
                    "bar": {"color": "#2196F3"},
                    "steps": [
                        {"range": [0, 60],  "color": "#ffcdd2"},
                        {"range": [60, 80], "color": "#fff9c4"},
                        {"range": [80, 100],"color": "#c8e6c9"},
                    ],
                    "threshold": {
                        "line": {"color": "red", "width": 3},
                        "thickness": 0.75, "value": 80,
                    },
                },
            ))
            gauge.update_layout(height=200, margin=dict(t=30,b=0,l=20,r=20))
            st.plotly_chart(gauge, use_container_width=True)

            col_a, col_b = st.columns(2)
            col_a.metric("하한미달 확률", f"{mc_below:.2f} %",
                         delta_color="inverse",
                         delta=("정상" if mc_below < 5 else "⚠ 주의"))
            col_b.metric("예가초과 확률", f"{mc_above:.2f} %")

        st.divider()

        # ── Monte Carlo 분포 차트 ──────────────────────────────────────────
        st.subheader("📊 예정가격 Monte Carlo 분포 (10,000회)")

        bid_val    = res["bid_recommended"]
        lower_vals = res["lower_rate"] * res["p_sim"]
        p_sim_arr  = res["p_sim"]

        valid_mask = (bid_val >= lower_vals) & (bid_val <= p_sim_arr)
        below_mask = bid_val < lower_vals
        above_mask = bid_val > p_sim_arr

        fig_mc = go.Figure()
        # 분포 히스토그램
        fig_mc.add_trace(go.Histogram(
            x=p_sim_arr / 1e6,
            nbinsx=80,
            name="예정가격 분포",
            marker_color="rgba(33,150,243,0.45)",
            marker_line=dict(color="rgba(33,150,243,0.8)", width=0.5),
        ))
        # 수직선: 하한, 추천입찰가, P_hat_adj
        for val, color, label, dash in [
            (res["lower_limit"]/1e6,  "#e53935", f"하한 {res['lower_limit']/1e6:.2f}M", "dash"),
            (bid_val/1e6,             "#1b5e20", f"추천투찰가 {bid_val/1e6:.2f}M", "solid"),
            (res["p_hat_adj"]/1e6,    "#0d47a1", f"P̂_adj {res['p_hat_adj']/1e6:.2f}M", "dot"),
        ]:
            fig_mc.add_vline(x=val, line_color=color, line_dash=dash, line_width=2,
                             annotation_text=label, annotation_position="top",
                             annotation_font_color=color)

        fig_mc.update_layout(
            xaxis_title="예정가격 (백만원)",
            yaxis_title="빈도",
            height=320,
            margin=dict(t=40, b=40),
            showlegend=False,
            template="plotly_white",
        )
        st.plotly_chart(fig_mc, use_container_width=True)

        # ── 계산 상세 ──────────────────────────────────────────────────────
        with st.expander("🔢 계산 상세 보기"):
            st.markdown(f"""
| 항목 | 값 |
|---|---|
| 기초금액 (B) | {base_amount:,.0f} 원 |
| 낙찰하한율 (λ) | {lower_rate:.3f} % = {res['lower_rate']:.5f} |
| Q0.2 (P_ratio) | {res['q20']:.5f} → {res['q20']*base_amount:,.0f} 원 |
| Q0.5 (P_ratio) | {res['q50']:.5f} → {res['q50']*base_amount:,.0f} 원 |
| Q0.8 (P_ratio) | {res['q80']:.5f} → {res['q80']*base_amount:,.0f} 원 |
| 안전마진 (δ_s) | +{res['sm']:.6f} |
| **P̂_adj** | **(Q50 + δ_s) × B = {res['p_hat_adj']:,.0f} 원** |
| **하한금액 추정** | **λ × P̂_adj = {res['lower_limit']:,.0f} 원** |
| 최적 δ (MC) | {res['best_delta']:,.0f} 원 |
| **★ 추천 투찰가** | **λ × P̂_adj + δ = {bid_val:,.0f} 원** |
| MC 유효확률 | {res['mc_valid']*100:.2f} % |
""")

        # ── 투찰 등록 ──────────────────────────────────────────────────────────
        st.divider()
        st.subheader("📝 이 공고 투찰 등록")

        # 공고번호: 위에서 직접 입력한 값 우선, 없으면 모니터링 탭 자동입력 값
        _af_notice_no = notice_no_inp.strip() or _af_data.get("notice_no", "")
        _af_bid_deadline = _af_data.get("bid_deadline", "")

        with st.form(key=f"bid_register_form_{_af_gen}"):
            reg_cols = st.columns([2, 2, 1])
            with reg_cols[0]:
                reg_notice_no = st.text_input(
                    "공고번호 ★ 필수",
                    value=_af_notice_no,
                    placeholder="예: R26BK01360650",
                    help="나라장터 공고번호 (상단 입력칸 또는 모니터링 탭에서 자동 입력됨)",
                )
                reg_deadline = st.text_input(
                    "입찰 마감일시",
                    value=_af_bid_deadline,
                    placeholder="예: 20250905 1400",
                )
            with reg_cols[1]:
                reg_bid_amt = st.number_input(
                    "내 투찰금액 (원) ★",
                    min_value=1_000_000,
                    max_value=50_000_000_000,
                    value=int(res["bid_recommended"]),
                    step=1_000,
                    format="%d",
                    help="실제 투찰 예정 금액 (추천가 기본 입력)",
                )
                reg_memo = st.text_area("메모", height=68, placeholder="자유 메모")
            with reg_cols[2]:
                st.markdown("<div style='padding-top:32px'></div>", unsafe_allow_html=True)
                reg_submit = st.form_submit_button(
                    "💾 등록",
                    type="primary",
                    use_container_width=True,
                )

            if reg_submit:
                if not reg_notice_no.strip():
                    st.error("공고번호를 입력하세요.")
                else:
                    _my_bid_rate = (
                        float(reg_bid_amt) / res["p_hat_adj"] * 100
                        if res.get("p_hat_adj") and res["p_hat_adj"] > 0
                        else None
                    )
                    _rec = {
                        "notice_no":      reg_notice_no.strip(),
                        "notice_name":    notice_name,
                        "org_name":       org_name,
                        "region":         region,
                        "work_type":      work_type,
                        "base_amount":    float(base_amount),
                        "lower_rate":     float(lower_rate),
                        "bid_deadline":   reg_deadline.strip() or None,
                        "open_datetime":  str(open_dt),
                        "my_bid_amount":  float(reg_bid_amt),
                        "my_bid_rate":    _my_bid_rate,
                        "recommended_amt": float(res["bid_recommended"]),
                        "mc_valid_pct":   float(res["mc_valid"] * 100),
                        "status":         "pending",
                        "memo":           reg_memo.strip() or None,
                    }
                    try:
                        _conn_reg = get_connection(DB_PATH)
                        upsert_my_bid(_conn_reg, _rec)
                        _conn_reg.commit()
                        _conn_reg.close()
                        st.session_state["rec_saved_ok"] = (
                            f"✅ 투찰 등록 완료!  공고번호: **{reg_notice_no.strip()}**  |  "
                            f"투찰가: **{int(reg_bid_amt):,} 원**  →  '내 입찰 이력' 탭에서 확인하세요."
                        )
                        st.session_state.pop("rec_res", None)  # 결과 클리어 → 폼 닫힘
                        st.rerun()  # 전체 재렌더 → 이력 탭도 갱신
                    except Exception as _reg_err:
                        st.error(f"❌ 등록 오류: {_reg_err}")


# ──────────────────────────────────────────────────────────────────────────────
# TAB 2 : 모델 수식 & 성능
# ──────────────────────────────────────────────────────────────────────────────

with tab_model:
    st.header("📐 모델 아키텍처 & 수식")

    # ── 개요 ──────────────────────────────────────────────────────────────────
    st.subheader("1. 목표 변수 (Target)")
    st.markdown("""
$$P_{ratio} = \\frac{\\text{예정가격 (est\\_price)}}{\\text{기초금액 (base\\_amount)}}$$

> 나라장터 공사 입찰에서 **예정가격 ÷ 기초금액**은 항상 **0.978 ~ 1.022** 범위에 분포합니다.
> 이 비율을 예측하면 → 예정가격 → 하한금액을 추정할 수 있습니다.
""")

    st.subheader("2. 피처 (Features)")
    feat_df = pd.DataFrame({
        "피처": ["org_name", "region", "work_type",
                  "log_base_amount", "open_month", "open_dow", "notice_name_len"],
        "타입": ["범주형", "범주형", "범주형",
                  "수치형", "수치형", "수치형", "수치형"],
        "설명": [
            "발주기관명 (Label Encoding)",
            "공사현장 지역 (Label Encoding)",
            "주공종명 (Label Encoding)",
            "log(1 + 기초금액) – 스케일 정규화",
            "개찰월 (1~12)",
            "개찰 요일 (0=월 ~ 6=일)",
            "공고명 길이 (텍스트 복잡도 proxy)",
        ],
    })
    st.dataframe(feat_df, use_container_width=True, hide_index=True)

    st.subheader("3. 알고리즘 – 분위수 회귀 (Quantile Regression)")
    st.markdown("""
    **Gradient Boosting Regressor** (`loss="quantile"`)를
    **Q0.2 / Q0.5 / Q0.8** 세 분위수에 대해 각각 학습합니다.
    """)
    st.markdown("""
<div class="formula-box">
# 분위수 손실 함수
L_q(y, ŷ) = q · max(y - ŷ, 0) + (1-q) · max(ŷ - y, 0)

# 예측
P̂_q = GBR_q( org_name, region, work_type,
              log_base, open_month, open_dow, name_len )
</div>
""", unsafe_allow_html=True)

    st.subheader("4. 안전마진 (Safety Margin)")
    st.markdown("""
<div class="formula-box">
# 학습 셋 잔차
residuals = y_true - P̂_0.5(X_train)     # 양수 = 과소추정

# Q0.85 분위수를 안전마진으로 사용
δ_s = quantile(residuals, 0.85)
</div>
""", unsafe_allow_html=True)
    st.info(f"현재 안전마진 δ_s = **+{bundle['safety_margin']:.6f}** "
            f"(학습 잔차 Q85 기준)")

    st.subheader("5. 추천 투찰가 계산 파이프라인")
    st.markdown("""
<div class="formula-box">
Step 1.  P̂_adj  = (Q50 + δ_s) × B           # 보수적 예정가격 추정
Step 2.  Lower  = λ × P̂_adj                  # 하한금액 추정 (λ = 낙찰하한율)
Step 3.  Monte Carlo (n=10,000)
           P_sim ~ Triangular(Q20·B, Q50·B, Q80·B)
           Find min δ s.t. P(λ·P_sim ≤ bid ≤ P_sim) ≥ 80%
           where bid(δ) = λ·P̂_adj + δ
Step 4.  bid* = λ·P̂_adj + δ_MC
         bid* = max(bid*, Lower + 1)         # 하한 이상 보장
         bid* = min(bid*, P̂_adj)             # 예가 이하 보장
</div>
""", unsafe_allow_html=True)

    st.subheader("6. 모델 하이퍼파라미터")
    from config import (N_ESTIMATORS, MAX_DEPTH, LEARNING_RATE,
                        SUBSAMPLE, MIN_SAMPLES_LEAF, QUANTILES)
    hp_df = pd.DataFrame({
        "파라미터": ["n_estimators", "max_depth", "learning_rate",
                     "subsample", "min_samples_leaf", "quantiles"],
        "값": [str(N_ESTIMATORS), str(MAX_DEPTH), str(LEARNING_RATE),
               str(SUBSAMPLE), str(MIN_SAMPLES_LEAF), str(QUANTILES)],
    })
    st.dataframe(hp_df, use_container_width=True, hide_index=True)

    st.divider()
    st.subheader("7. 검증 성능")
    col_a, col_b, col_c, col_d = st.columns(4)
    col_a.metric("Train N", f"{stats['n_train']:,}")
    col_b.metric("Test N",  f"{stats['n_test']:,}")
    col_c.metric("Test MAE",  f"{stats['test_mae']:.5f}")
    col_d.metric("Test RMSE", f"{stats['test_rmse']:.5f}")

    st.caption("""
**MAE 해석**: P_ratio 오차 0.006 ≈ 기초금액 3억 기준 ±180만원 수준의 예정가격 예측 오차
""")

    # 분위수 커버리지 테이블
    coverage_note = """
| 분위수 | 이상적 커버리지 | 실제 커버리지 |
|---|---|---|
| Q0.20 | 20% | ~28% (보수적) |
| Q0.50 | 50% | ~58% |
| Q0.80 | 80% | ~80% ✅ |
"""
    st.markdown(coverage_note)


# ──────────────────────────────────────────────────────────────────────────────
# TAB 3 : 학습 데이터 분석
# ──────────────────────────────────────────────────────────────────────────────

with tab_data:
    st.header("📈 학습 데이터 분석")

    # ── P_ratio 히스토그램 ────────────────────────────────────────────────────
    c_left, c_right = st.columns(2)

    with c_left:
        st.subheader("P_ratio 분포 (전체 학습 풀)")
        ratios = db["ratios"]
        fig_pr = go.Figure()
        fig_pr.add_trace(go.Histogram(
            x=ratios, nbinsx=60,
            marker_color="rgba(33,150,243,0.6)",
            marker_line=dict(color="rgba(33,150,243,0.9)", width=0.5),
            name="P_ratio",
        ))
        fig_pr.add_vline(x=np.mean(ratios), line_color="red", line_dash="dash",
                         annotation_text=f"평균 {np.mean(ratios):.4f}")
        fig_pr.update_layout(
            xaxis_title="P_ratio = est_price / base_amount",
            yaxis_title="빈도",
            height=300, margin=dict(t=20,b=40),
            template="plotly_white", showlegend=False,
        )
        st.plotly_chart(fig_pr, use_container_width=True)

        pr_arr = np.array(ratios)
        st.dataframe(pd.DataFrame({
            "통계": ["샘플 수", "평균", "중앙값", "표준편차", "최솟값", "최댓값", "IQR"],
            "값": [
                f"{len(ratios):,}",
                f"{np.mean(pr_arr):.5f}",
                f"{np.median(pr_arr):.5f}",
                f"{np.std(pr_arr):.5f}",
                f"{np.min(pr_arr):.5f}",
                f"{np.max(pr_arr):.5f}",
                f"{np.percentile(pr_arr,75)-np.percentile(pr_arr,25):.5f}",
            ],
        }), use_container_width=True, hide_index=True)

    with c_right:
        st.subheader("낙찰하한율 분포 (경기 지역)")
        lr_arr = np.array(db["lr_vals"])
        fig_lr = go.Figure()
        fig_lr.add_trace(go.Histogram(
            x=lr_arr, nbinsx=50,
            marker_color="rgba(76,175,80,0.6)",
            marker_line=dict(color="rgba(76,175,80,0.9)", width=0.5),
        ))
        fig_lr.add_vline(x=np.mean(lr_arr), line_color="red", line_dash="dash",
                         annotation_text=f"평균 {np.mean(lr_arr):.3f}%")
        fig_lr.update_layout(
            xaxis_title="낙찰하한율 (%)",
            yaxis_title="빈도",
            height=300, margin=dict(t=20,b=40),
            template="plotly_white", showlegend=False,
        )
        st.plotly_chart(fig_lr, use_container_width=True)

        st.dataframe(pd.DataFrame({
            "통계": ["샘플 수", "평균", "중앙값", "최솟값", "최댓값"],
            "값": [
                f"{len(lr_arr):,}",
                f"{np.mean(lr_arr):.3f} %",
                f"{np.median(lr_arr):.3f} %",
                f"{np.min(lr_arr):.3f} %",
                f"{np.max(lr_arr):.3f} %",
            ],
        }), use_container_width=True, hide_index=True)

    st.divider()

    # ── P_ratio 시계열 ────────────────────────────────────────────────────────
    st.subheader("P_ratio 시계열 (경기 지역 학습 데이터)")
    ts_rows = db["ts_rows"]
    if ts_rows:
        ts_df = pd.DataFrame(ts_rows, columns=["open_datetime", "P_ratio"])
        ts_df["open_datetime"] = pd.to_datetime(ts_df["open_datetime"], errors="coerce")
        ts_df = ts_df.dropna(subset=["open_datetime"]).sort_values("open_datetime")

        fig_ts = go.Figure()
        fig_ts.add_trace(go.Scatter(
            x=ts_df["open_datetime"], y=ts_df["P_ratio"],
            mode="markers", name="P_ratio",
            marker=dict(size=5, color="rgba(33,150,243,0.6)"),
        ))
        fig_ts.add_hline(y=ts_df["P_ratio"].mean(), line_color="red",
                          line_dash="dash",
                          annotation_text=f"평균 {ts_df['P_ratio'].mean():.4f}")
        fig_ts.update_layout(
            xaxis_title="개찰일시",
            yaxis_title="P_ratio",
            height=300, margin=dict(t=20,b=40),
            template="plotly_white",
        )
        st.plotly_chart(fig_ts, use_container_width=True)
    else:
        st.info("시계열 데이터 없음")

    st.divider()

    # ── 투찰률 & gap 분석 ─────────────────────────────────────────────────────
    ba = load_bid_analysis()

    st.subheader("📊 투찰률 분석")
    st.caption(f"낙찰사의 투찰금액 ÷ 예정가격 × 100 | "
               f"총 {len(ba['bid_rates']):,}건 | "
               f"gap 데이터: {len(ba['gaps']):,}건")

    c_br, c_gap = st.columns(2)

    with c_br:
        st.markdown("**투찰률 분포**")
        br_arr = np.array(ba["bid_rates"])
        if len(br_arr) > 0:
            fig_br = go.Figure()
            fig_br.add_trace(go.Histogram(
                x=br_arr, nbinsx=60,
                marker_color="rgba(156,39,176,0.55)",
                marker_line=dict(color="rgba(156,39,176,0.85)", width=0.5),
            ))
            fig_br.add_vline(x=float(np.mean(br_arr)), line_color="red",
                             line_dash="dash",
                             annotation_text=f"평균 {np.mean(br_arr):.2f}%")
            fig_br.add_vline(x=float(np.median(br_arr)), line_color="orange",
                             line_dash="dot",
                             annotation_text=f"중앙 {np.median(br_arr):.2f}%")
            fig_br.update_layout(
                xaxis_title="투찰률 (%)",
                yaxis_title="빈도",
                height=290, margin=dict(t=20, b=40),
                template="plotly_white", showlegend=False,
            )
            st.plotly_chart(fig_br, use_container_width=True)
            st.dataframe(pd.DataFrame({
                "통계": ["샘플 수", "평균", "중앙값", "표준편차", "최솟값", "최댓값"],
                "값": [
                    f"{len(br_arr):,}",
                    f"{np.mean(br_arr):.4f} %",
                    f"{np.median(br_arr):.4f} %",
                    f"{np.std(br_arr):.4f} %",
                    f"{np.min(br_arr):.4f} %",
                    f"{np.max(br_arr):.4f} %",
                ],
            }), use_container_width=True, hide_index=True)
        else:
            st.info("투찰률 데이터 없음")

    with c_gap:
        st.markdown("**gap 분포** (투찰률 − 낙찰하한율)")
        gap_arr = np.array(ba["gaps"])
        if len(gap_arr) > 0:
            fig_gap = go.Figure()
            fig_gap.add_trace(go.Histogram(
                x=gap_arr, nbinsx=60,
                marker_color="rgba(255,152,0,0.55)",
                marker_line=dict(color="rgba(255,152,0,0.85)", width=0.5),
            ))
            fig_gap.add_vline(x=0, line_color="red", line_dash="dash",
                              annotation_text="하한율=투찰률")
            fig_gap.add_vline(x=float(np.mean(gap_arr)), line_color="green",
                              line_dash="dot",
                              annotation_text=f"평균 {np.mean(gap_arr):+.3f}%p")
            fig_gap.update_layout(
                xaxis_title="gap = 투찰률 − 낙찰하한율 (%p)",
                yaxis_title="빈도",
                height=290, margin=dict(t=20, b=40),
                template="plotly_white", showlegend=False,
            )
            st.plotly_chart(fig_gap, use_container_width=True)
            pct_above = float(np.mean(gap_arr > 0)) * 100
            st.dataframe(pd.DataFrame({
                "통계": ["샘플 수", "평균 gap", "중앙 gap", "표준편차", "하한 초과율"],
                "값": [
                    f"{len(gap_arr):,}",
                    f"{np.mean(gap_arr):+.4f} %p",
                    f"{np.median(gap_arr):+.4f} %p",
                    f"{np.std(gap_arr):.4f} %p",
                    f"{pct_above:.1f} %",
                ],
            }), use_container_width=True, hide_index=True)
        else:
            st.info("gap 데이터 없음")

    st.divider()

    # ── 참가업체수 / 경쟁률 ──────────────────────────────────────────────────
    st.subheader("👥 참가업체수 (경쟁률) 분포")
    bid_arr = np.array(ba["bidders"])
    if len(bid_arr) > 0:
        c_bl, c_br2 = st.columns([3, 1])
        with c_bl:
            bid_clip = bid_arr[bid_arr <= 200]
            fig_bid = go.Figure()
            fig_bid.add_trace(go.Histogram(
                x=bid_clip, nbinsx=50,
                marker_color="rgba(0,150,136,0.55)",
                marker_line=dict(color="rgba(0,150,136,0.85)", width=0.5),
            ))
            fig_bid.add_vline(x=float(np.median(bid_arr)), line_color="red",
                              line_dash="dash",
                              annotation_text=f"중앙 {int(np.median(bid_arr))}개사")
            fig_bid.update_layout(
                xaxis_title="참가업체수 (0~200개사 표시)",
                yaxis_title="빈도",
                height=270, margin=dict(t=20, b=40),
                template="plotly_white", showlegend=False,
            )
            st.plotly_chart(fig_bid, use_container_width=True)
        with c_br2:
            st.dataframe(pd.DataFrame({
                "통계": ["샘플 수", "평균", "중앙값", "최솟값", "최댓값", "≤200 비율"],
                "값": [
                    f"{len(bid_arr):,}",
                    f"{np.mean(bid_arr):.1f}개사",
                    f"{int(np.median(bid_arr))}개사",
                    f"{int(np.min(bid_arr))}개사",
                    f"{int(np.max(bid_arr))}개사",
                    f"{float(np.mean(bid_arr<=200))*100:.1f}%",
                ],
            }), use_container_width=True, hide_index=True)
    else:
        st.info("참가업체수 데이터 없음")

    st.divider()

    # ── 월별 투찰률 추이 (경기) ──────────────────────────────────────────────
    st.subheader("📅 월별 투찰률 추이 (경기 지역)")
    monthly_br = ba["monthly_br"]
    if monthly_br:
        mbr_df = pd.DataFrame(monthly_br,
                              columns=["월", "건수", "평균투찰률", "최소투찰률", "최대투찰률"])
        fig_mbr = go.Figure()
        fig_mbr.add_trace(go.Bar(
            x=mbr_df["월"], y=mbr_df["건수"],
            name="건수",
            marker_color="rgba(156,39,176,0.2)",
            yaxis="y2",
        ))
        fig_mbr.add_trace(go.Scatter(
            x=list(mbr_df["월"]) + list(mbr_df["월"])[::-1],
            y=list(mbr_df["최대투찰률"]) + list(mbr_df["최소투찰률"])[::-1],
            fill="toself",
            fillcolor="rgba(156,39,176,0.08)",
            line=dict(color="rgba(0,0,0,0)"),
            name="투찰률 범위",
        ))
        fig_mbr.add_trace(go.Scatter(
            x=mbr_df["월"], y=mbr_df["평균투찰률"],
            mode="lines+markers", name="평균 투찰률",
            line=dict(color="#7b1fa2", width=2.5),
            marker=dict(size=7),
        ))
        if len(ba["bid_rates"]) > 0:
            overall_mean = float(np.mean(np.array(ba["bid_rates"])))
            fig_mbr.add_hline(
                y=overall_mean, line_color="red", line_dash="dash",
                annotation_text=f"전체평균 {overall_mean:.2f}%")
        fig_mbr.update_layout(
            xaxis_title="월",
            yaxis=dict(title="투찰률 (%)", tickformat=".2f"),
            yaxis2=dict(title="건수", overlaying="y", side="right",
                        showgrid=False, zeroline=False),
            height=320, margin=dict(t=40, b=40),
            template="plotly_white",
            legend=dict(orientation="h", yanchor="bottom", y=1.02,
                        xanchor="right", x=1),
        )
        st.plotly_chart(fig_mbr, use_container_width=True)
    else:
        st.info("월별 투찰률 데이터 없음")

    st.divider()

    # ── 데이터 수집 흐름 ──────────────────────────────────────────────────────
    st.subheader("데이터 수집 파이프라인")
    st.markdown("""
| 단계 | 수집 방법 | 수집 내용 | 현황 |
|---|---|---|---|
| Step 1 | `getOpengResultListInfoCnstwk` API | 개찰결과 (공고번호, 기관명, 낙찰금액) | ✅ 14,355건 |
| Step 2a | `getOpengResultListInfoCnstwkPreparPcDetail` API | **예정가격 + 예비가격 15종** (2023-01 한정) | ✅ ~992건 |
| Step 2b | **opengCorpInfo 역산** (API 불요) | est_price = 투찰금액 ÷ (투찰률÷100) | ✅ **12,905건 추가** |
| Step 3 | `getScsbidListSttusCnstwk` API | 낙찰정보 (낙찰금액, 참가업체수) | ✅ 15,274건 |
| Step 4 | `getBidPblancListInfoCnstwk` API | 입찰공고 (지역, 업종, 하한율, 기초금액) | ✅ 16,377건 |

> **현황**: Step 2b 역산으로 est_price 보유 레코드가 **992 → 13,897건**으로 확대.
> 단, `base_amount` 수집은 API 복구 후 `base_amount_watcher.py`가 자동 진행합니다.
> (P_ratio 학습을 위해선 base_amount도 필요 – 현재 학습 가능 샘플 ≈ 988건)
""")


# ──────────────────────────────────────────────────────────────────────────────
# TAB 4 : 기간별 재학습
# ──────────────────────────────────────────────────────────────────────────────

with tab_retrain:
    st.header("⚙️ 기간별 재학습")
    st.markdown("""
학습에 사용할 데이터의 **날짜 범위**와 **지역 / 업종 필터**를 설정하고,
해당 기간의 데이터로 새 모델을 학습한 뒤 성능을 비교해 보세요.

> 💡 최근 기간 데이터만 사용하면 최신 입찰 패턴을 더 잘 반영할 수 있습니다.
> 학습 결과는 **임시 모델**에 저장되며, 비교 후 "적용" 버튼으로 교체합니다.
""")

    # ── 학습 가능 데이터 현황 ─────────────────────────────────────────────────
    td = load_trainable_detail()
    mn_dt  = td["min_dt"]
    mx_dt  = td["max_dt"]
    tot_tr = td["total"]

    c1, c2, c3 = st.columns(3)
    c1.metric("학습 가능 전체", f"{tot_tr:,} 건")
    c2.metric("최초 개찰일", (mn_dt or "?")[:10])
    c3.metric("최근 개찰일", (mx_dt or "?")[:10])

    # ── 월별 P_ratio 추이 차트 ────────────────────────────────────────────────
    if td["monthly"]:
        m_df = pd.DataFrame(td["monthly"],
                            columns=["월", "건수", "평균PR", "최소PR", "최대PR"])

        fig_m = go.Figure()
        # 배경 바: 건수 (오른쪽 축)
        fig_m.add_trace(go.Bar(
            x=m_df["월"], y=m_df["건수"],
            name="건수",
            marker_color="rgba(33,150,243,0.25)",
            yaxis="y2",
        ))
        # 최솟값 ~ 최댓값 범위 음영
        fig_m.add_trace(go.Scatter(
            x=list(m_df["월"]) + list(m_df["월"])[::-1],
            y=list(m_df["최대PR"]) + list(m_df["최소PR"])[::-1],
            fill="toself",
            fillcolor="rgba(229,57,53,0.08)",
            line=dict(color="rgba(0,0,0,0)"),
            name="P_ratio 범위",
            showlegend=True,
        ))
        # 평균 P_ratio 선
        fig_m.add_trace(go.Scatter(
            x=m_df["월"], y=m_df["평균PR"],
            mode="lines+markers", name="평균 P_ratio",
            line=dict(color="#e53935", width=2.5),
            marker=dict(size=8, symbol="circle"),
        ))

        fig_m.update_layout(
            title="월별 P_ratio 평균 추이 & 학습 건수",
            xaxis_title="월",
            yaxis=dict(title="P_ratio", tickformat=".4f"),
            yaxis2=dict(title="건수", overlaying="y", side="right",
                        showgrid=False, zeroline=False),
            height=340, margin=dict(t=50, b=40),
            template="plotly_white",
            legend=dict(orientation="h", yanchor="bottom", y=1.02,
                        xanchor="right", x=1),
        )
        st.plotly_chart(fig_m, use_container_width=True)
    else:
        st.info("월별 데이터 없음 – DB에 학습 가능 레코드가 없습니다.")

    st.divider()

    # ── 재학습 파라미터 설정 ──────────────────────────────────────────────────
    st.subheader("📅 학습 기간 & 필터 설정")

    default_start = date_cls.fromisoformat((mn_dt or "2023-01-01")[:10])
    default_end   = date_cls.fromisoformat((mx_dt or "2023-01-31")[:10])

    c_s, c_e = st.columns(2)
    with c_s:
        rt_start = st.date_input(
            "학습 시작일",
            value=default_start,
            min_value=default_start,
            max_value=default_end,
            key="rt_start",
        )
    with c_e:
        rt_end = st.date_input(
            "학습 종료일",
            value=default_end,
            min_value=default_start,
            max_value=default_end,
            key="rt_end",
        )

    c_r, c_w = st.columns(2)
    with c_r:
        rt_regions = st.multiselect(
            "지역 필터 (비워두면 전체)",
            options=db["regions"],
            default=[r for r in ["경기"] if r in db["regions"]],
            key="rt_regions",
            help="선택한 지역 키워드로 LIKE 검색합니다.",
        )
    with c_w:
        rt_work_types = st.multiselect(
            "업종 필터 (비워두면 전체)",
            options=db["work_types"],
            default=[],
            key="rt_work_types",
        )

    # ── 예상 건수 미리보기 ────────────────────────────────────────────────────
    def _preview_count(ds, de, regions, work_types):
        _conn = sqlite3.connect(DB_PATH)
        _c    = _conn.cursor()
        conds = [
            "base_amount > 0", "est_price > 0",
            "open_datetime >= ?", "open_datetime <= ?",
        ]
        args = [str(ds), str(de) + " 23:59:59"]
        if regions:
            conds.append("(" + " OR ".join(["region LIKE ?"] * len(regions)) + ")")
            args.extend(f"%{r}%" for r in regions)
        if work_types:
            conds.append("(" + " OR ".join(["work_type LIKE ?"] * len(work_types)) + ")")
            args.extend(f"%{w}%" for w in work_types)
        sql2 = "SELECT COUNT(*) FROM tenders WHERE " + " AND ".join(conds)
        n2 = _c.execute(sql2, args).fetchone()[0]
        _conn.close()
        return n2

    preview_n = _preview_count(rt_start, rt_end, rt_regions, rt_work_types)

    c_prev, c_btn = st.columns([3, 1])
    with c_prev:
        if preview_n < 30:
            st.metric("예상 학습 건수", f"{preview_n:,} 건",
                      delta="⚠ 데이터 부족 (30건 미만이면 모델 신뢰도 낮음)",
                      delta_color="inverse")
        else:
            st.metric("예상 학습 건수", f"{preview_n:,} 건",
                      delta=f"학습 가능  (전체의 {preview_n/max(tot_tr,1)*100:.0f}%)")
    with c_btn:
        st.write("")  # 수직 정렬용 공백
        retrain_btn = st.button(
            "🔄 재학습 시작",
            type="primary",
            disabled=(preview_n < 5),
            use_container_width=True,
            key="retrain_btn",
        )

    # ── 재학습 실행 ───────────────────────────────────────────────────────────
    if retrain_btn:
        with st.spinner(f"모델 학습 중 … ({preview_n}건, 약 5~30초 소요)"):
            try:
                from train import run_train
                new_bundle = run_train(
                    db_path=DB_PATH,
                    model_path=TEMP_MODEL_PATH,
                    filter_regions=rt_regions or [],
                    filter_work_types=rt_work_types or [],
                    date_start=str(rt_start),
                    date_end=str(rt_end),
                )
                if new_bundle:
                    st.session_state["retrain_bundle"]  = new_bundle
                    st.session_state["retrain_done"]    = True
                    st.session_state["retrain_regions"] = rt_regions
                    st.session_state["retrain_start"]   = str(rt_start)
                    st.session_state["retrain_end"]     = str(rt_end)
                    st.success("✅ 재학습 완료! 아래에서 성능을 비교하세요.")
                else:
                    st.error("❌ 재학습 실패: 유효한 학습 데이터가 없습니다.")
            except Exception as _exc:
                st.error(f"❌ 재학습 오류: {_exc}")

    # ── 결과 비교 ─────────────────────────────────────────────────────────────
    if st.session_state.get("retrain_done") and "retrain_bundle" in st.session_state:
        new_b = st.session_state["retrain_bundle"]
        new_s = new_b["train_stats"]

        st.divider()
        st.subheader("📊 모델 성능 비교")

        col_old, col_sep, col_new = st.columns([5, 1, 5])

        with col_old:
            st.markdown("#### 🔵 현재 적용 모델")
            st.metric("학습 건수", f"{stats['n_train']:,}")
            st.metric("검증 건수", f"{stats['n_test']:,}")
            if "test_mae" in stats:
                st.metric("MAE",  f"{stats['test_mae']:.5f}")
                st.metric("RMSE", f"{stats['test_rmse']:.5f}")
            if "sim_valid_rate" in stats:
                st.metric("모의 유효율", f"{stats['sim_valid_rate']*100:.1f} %")
            st.metric("안전마진 δ_s", f"{bundle.get('safety_margin',0):+.6f}")
            _td = bundle.get("train_date","?")[:10]
            _fr = bundle.get("filter_regions") or ["전체"]
            _ds = bundle.get("date_start"); _de = bundle.get("date_end")
            st.caption(f"학습일: {_td}")
            st.caption(f"지역: {', '.join(_fr)}")
            if _ds or _de:
                st.caption(f"기간: {_ds or '전체'} ~ {_de or '전체'}")

        with col_sep:
            st.markdown("<div style='text-align:center; font-size:2rem; padding-top:80px'>⟷</div>",
                        unsafe_allow_html=True)

        with col_new:
            st.markdown("#### 🟢 신규 모델 (재학습)")
            n_diff = new_s["n_train"] - stats.get("n_train", new_s["n_train"])
            st.metric("학습 건수", f"{new_s['n_train']:,}",
                      delta=f"{n_diff:+,}")
            st.metric("검증 건수", f"{new_s['n_test']:,}")
            if "test_mae" in new_s:
                mae_d = new_s["test_mae"] - stats.get("test_mae", new_s["test_mae"])
                st.metric("MAE",  f"{new_s['test_mae']:.5f}",
                          delta=f"{mae_d:+.5f}", delta_color="inverse")
                rmse_d = new_s["test_rmse"] - stats.get("test_rmse", new_s["test_rmse"])
                st.metric("RMSE", f"{new_s['test_rmse']:.5f}",
                          delta=f"{rmse_d:+.5f}", delta_color="inverse")
            if "sim_valid_rate" in new_s:
                vr_d = (new_s["sim_valid_rate"] - stats.get("sim_valid_rate",
                        new_s["sim_valid_rate"])) * 100
                st.metric("모의 유효율", f"{new_s['sim_valid_rate']*100:.1f} %",
                          delta=f"{vr_d:+.1f}%")
            new_sm = new_b.get("safety_margin", 0)
            sm_d   = new_sm - bundle.get("safety_margin", 0)
            st.metric("안전마진 δ_s", f"{new_sm:+.6f}",
                      delta=f"{sm_d:+.6f}", delta_color="off")
            _nfr = st.session_state.get("retrain_regions") or ["전체"]
            st.caption(f"학습일: {datetime.now().strftime('%Y-%m-%d')}")
            st.caption(f"지역: {', '.join(_nfr) if _nfr else '전체'}")
            st.caption(f"기간: {st.session_state.get('retrain_start','?')} "
                       f"~ {st.session_state.get('retrain_end','?')}")

        # ── P_ratio 분포 비교 차트 ────────────────────────────────────────────
        st.divider()
        st.subheader("📉 P_ratio 분포 비교")

        # 현재 모델 학습 데이터 P_ratio (db["ratios"] = 전체, ts_rows = 경기)
        old_ratios = np.array(db["ratios"])

        # 신규 모델 학습 데이터 P_ratio: 실제로 사용된 레코드를 DB에서 다시 읽기
        _conn3 = sqlite3.connect(DB_PATH)
        _c3    = _conn3.cursor()
        _conds = ["base_amount>0","est_price>0",
                  "open_datetime >= ?", "open_datetime <= ?"]
        _args  = [st.session_state.get("retrain_start","2000-01-01"),
                  st.session_state.get("retrain_end","2099-12-31") + " 23:59:59"]
        _rr    = st.session_state.get("retrain_regions") or []
        _ww    = new_b.get("filter_work_types") or []
        if _rr:
            _conds.append("(" + " OR ".join(["region LIKE ?"] * len(_rr)) + ")")
            _args.extend(f"%{r}%" for r in _rr)
        if _ww:
            _conds.append("(" + " OR ".join(["work_type LIKE ?"] * len(_ww)) + ")")
            _args.extend(f"%{w}%" for w in _ww)
        _c3.execute(
            "SELECT CAST(est_price AS REAL)/base_amount FROM tenders WHERE "
            + " AND ".join(_conds), _args
        )
        new_ratios = np.array([r[0] for r in _c3.fetchall() if r[0]])
        _conn3.close()

        fig_cmp = go.Figure()
        fig_cmp.add_trace(go.Histogram(
            x=old_ratios, nbinsx=60, name="현재 모델 데이터",
            marker_color="rgba(33,150,243,0.45)",
            marker_line=dict(color="rgba(33,150,243,0.8)", width=0.5),
            opacity=0.75,
        ))
        if len(new_ratios) > 0:
            fig_cmp.add_trace(go.Histogram(
                x=new_ratios, nbinsx=60, name="신규 모델 데이터",
                marker_color="rgba(76,175,80,0.45)",
                marker_line=dict(color="rgba(76,175,80,0.8)", width=0.5),
                opacity=0.75,
            ))
            fig_cmp.add_vline(x=float(np.mean(new_ratios)), line_color="#388e3c",
                              line_dash="dash",
                              annotation_text=f"신규 평균 {np.mean(new_ratios):.4f}",
                              annotation_font_color="#388e3c")
        fig_cmp.add_vline(x=float(np.mean(old_ratios)), line_color="#1565c0",
                          line_dash="dot",
                          annotation_text=f"현재 평균 {np.mean(old_ratios):.4f}",
                          annotation_font_color="#1565c0")
        fig_cmp.update_layout(
            barmode="overlay",
            xaxis_title="P_ratio = est_price / base_amount",
            yaxis_title="빈도",
            height=300, margin=dict(t=30,b=40),
            template="plotly_white",
            legend=dict(orientation="h", yanchor="bottom", y=1.02),
        )
        st.plotly_chart(fig_cmp, use_container_width=True)

        # ── 적용 / 취소 버튼 ──────────────────────────────────────────────────
        st.divider()
        c_apply, c_cancel = st.columns(2)
        with c_apply:
            apply_btn = st.button(
                "✅ 신규 모델을 현재 모델로 적용",
                type="primary",
                use_container_width=True,
                key="apply_btn",
            )
        with c_cancel:
            cancel_btn = st.button(
                "❌ 취소 (결과 버리기)",
                use_container_width=True,
                key="cancel_btn",
            )

        if apply_btn:
            if Path(TEMP_MODEL_PATH).exists():
                shutil.copy(TEMP_MODEL_PATH, MODEL_PATH)
                # 캐시 초기화 → 다음 렌더링에서 새 모델 로드
                load_model.clear()
                load_db_stats.clear()
                load_trainable_detail.clear()
                for key in ["retrain_bundle","retrain_done",
                            "retrain_regions","retrain_start","retrain_end"]:
                    st.session_state.pop(key, None)
                st.success("✅ 모델이 교체되었습니다! 사이드바 지표가 자동으로 갱신됩니다.")
                st.rerun()
            else:
                st.error("임시 모델 파일을 찾을 수 없습니다. 재학습을 다시 시도하세요.")

        if cancel_btn:
            for key in ["retrain_bundle","retrain_done",
                        "retrain_regions","retrain_start","retrain_end"]:
                st.session_state.pop(key, None)
            st.rerun()


# ──────────────────────────────────────────────────────────────────────────────
# TAB 6 : 내 입찰 이력
# ──────────────────────────────────────────────────────────────────────────────

with tab_mybids:
    st.header("📋 내 입찰 이력")

    # ── 데이터 로드 ───────────────────────────────────────────────────────────
    _conn_mb = get_connection(DB_PATH)
    _my_all  = get_my_bids(_conn_mb)
    _conn_mb.close()

    if not _my_all:
        st.info("아직 등록된 투찰 이력이 없습니다.  \n"
                "**🎯 입찰가 추천** 탭에서 추천가 계산 후 하단 '투찰 등록' 폼을 사용하세요.")
    else:
        # ── 요약 통계 ─────────────────────────────────────────────────────────
        _total     = len(_my_all)
        _won       = sum(1 for b in _my_all if b["status"] == "won")
        _lost      = sum(1 for b in _my_all if b["status"] == "lost")
        _pending   = sum(1 for b in _my_all if b["status"] == "pending")
        _invalid   = sum(1 for b in _my_all if b["status"] == "invalid")
        _win_rate  = (_won / (_won + _lost) * 100) if (_won + _lost) > 0 else 0
        _total_amt = sum(b["my_bid_amount"] for b in _my_all if b.get("my_bid_amount"))

        mb_c1, mb_c2, mb_c3, mb_c4, mb_c5 = st.columns(5)
        mb_c1.metric("총 투찰 건수", f"{_total}건")
        mb_c2.metric("낙찰", f"{_won}건",
                     delta=f"승률 {_win_rate:.1f}%",
                     delta_color="normal" if _won > 0 else "off")
        mb_c3.metric("미낙찰", f"{_lost}건")
        mb_c4.metric("대기중", f"{_pending}건")
        mb_c5.metric("투찰 총액", f"{_total_amt/1e6:.1f}M" if _total_amt else "-")

        st.divider()

        # ── 상태별 탭 ─────────────────────────────────────────────────────────
        status_order = {
            "pending": ("⏳ 대기중", "#1565c0"),
            "won":     ("🏆 낙찰",   "#2e7d32"),
            "lost":    ("❌ 미낙찰", "#c62828"),
            "invalid": ("⚠️ 유찰",  "#e65100"),
        }

        filter_status = st.radio(
            "필터",
            options=["전체"] + list(status_order.keys()),
            format_func=lambda x: "📋 전체" if x == "전체" else status_order[x][0],
            horizontal=True,
        )

        _filtered = (
            _my_all if filter_status == "전체"
            else [b for b in _my_all if b["status"] == filter_status]
        )

        if not _filtered:
            st.info("해당 상태의 투찰 이력이 없습니다.")
        else:
            # ── 이력 테이블 ───────────────────────────────────────────────────
            _tbl_rows = []
            for b in _filtered:
                _tbl_rows.append({
                    "상태":           status_order.get(b["status"], ("?", "#888"))[0],
                    "공고번호":       b["notice_no"],
                    "공고명":         (b.get("notice_name") or "")[:30],
                    "기관":           b.get("org_name") or "-",
                    "기초금액(만원)": f"{int(b['base_amount']/10000):,}" if b.get("base_amount") else "-",
                    "내 투찰가":      f"{int(b['my_bid_amount']):,}" if b.get("my_bid_amount") else "-",
                    "투찰율(%)":      f"{b['my_bid_rate']:.3f}" if b.get("my_bid_rate") else "-",
                    "추천가":         f"{int(b['recommended_amt']):,}" if b.get("recommended_amt") else "-",
                    "MC유효율(%)":    f"{b['mc_valid_pct']:.1f}" if b.get("mc_valid_pct") else "-",
                    "개찰예정":       (b.get("open_datetime") or "")[:16],
                    "실제낙찰가":     f"{int(b['actual_win_amt']):,}" if b.get("actual_win_amt") else "-",
                    "메모":           b.get("memo") or "",
                })

            _df_mb = pd.DataFrame(_tbl_rows)

            # ── 엑셀 다운로드 (숫자 원본값 사용 → 콤마 깨짐 방지) ─────────────
            import io as _io
            _xl_rows = []
            for b in _filtered:
                _xl_rows.append({
                    "상태":        status_order.get(b["status"], ("?", "#888"))[0],
                    "공고번호":    b.get("notice_no") or "",
                    "공고명":      b.get("notice_name") or "",
                    "기관":        b.get("org_name") or "",
                    "기초금액(원)": int(b["base_amount"]) if b.get("base_amount") else None,
                    "내 투찰가(원)": int(b["my_bid_amount"]) if b.get("my_bid_amount") else None,
                    "투찰율(%)":   round(b["my_bid_rate"], 5) if b.get("my_bid_rate") else None,
                    "추천가(원)":  int(b["recommended_amt"]) if b.get("recommended_amt") else None,
                    "MC유효율(%)": round(b["mc_valid_pct"], 2) if b.get("mc_valid_pct") else None,
                    "개찰예정":    (b.get("open_datetime") or "")[:16],
                    "입찰마감":    b.get("bid_deadline") or "",
                    "실제낙찰가(원)": int(b["actual_win_amt"]) if b.get("actual_win_amt") else None,
                    "내가낙찰":    bool(b.get("is_my_win", 0)),
                    "메모":        b.get("memo") or "",
                })
            _xl_buf = _io.BytesIO()
            pd.DataFrame(_xl_rows).to_excel(_xl_buf, index=False, engine="openpyxl")

            _mb_hdr, _mb_dl = st.columns([5, 1])
            with _mb_hdr:
                st.caption(f"총 {len(_filtered)}건")
            with _mb_dl:
                st.download_button(
                    "📥 엑셀",
                    data=_xl_buf.getvalue(),
                    file_name=f"my_bids_{date_cls.today()}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True,
                )
            st.dataframe(_df_mb, use_container_width=True, hide_index=True)

            # ── 개별 이력 관리 ────────────────────────────────────────────────
            st.divider()
            st.subheader("🔧 이력 수정 / 삭제")

            _notice_options = [
                f"{b['notice_no']} | {(b.get('notice_name') or '')[:20]}"
                for b in _filtered
            ]
            _sel_idx = st.selectbox(
                "수정할 이력 선택",
                range(len(_filtered)),
                format_func=lambda i: _notice_options[i],
            )
            _sel_bid = _filtered[_sel_idx]

            with st.expander("✏️ 상태 업데이트 & 실제 결과 입력"):
                up_cols = st.columns([1, 1, 1, 1])
                with up_cols[0]:
                    up_status = st.selectbox(
                        "상태 변경",
                        options=["pending", "won", "lost", "invalid"],
                        index=["pending", "won", "lost", "invalid"].index(
                            _sel_bid.get("status", "pending")
                        ),
                        format_func=lambda x: status_order[x][0],
                    )
                with up_cols[1]:
                    up_win_amt = st.number_input(
                        "실제 낙찰가 (원)",
                        min_value=0,
                        value=int(_sel_bid.get("actual_win_amt") or 0),
                        step=1_000,
                        format="%d",
                    )
                with up_cols[2]:
                    up_is_win = st.checkbox(
                        "내가 낙찰",
                        value=bool(_sel_bid.get("is_my_win", 0)),
                    )
                with up_cols[3]:
                    st.markdown("<div style='padding-top:28px'></div>", unsafe_allow_html=True)
                    if st.button("💾 저장", key="mb_update_btn", use_container_width=True, type="primary"):
                        try:
                            _conn_up2 = get_connection(DB_PATH)
                            update_my_bid_result(
                                _conn_up2,
                                _sel_bid["notice_no"],
                                status=up_status,
                                actual_win_amt=float(up_win_amt) if up_win_amt > 0 else None,
                                is_my_win=1 if up_is_win else 0,
                            )
                            _conn_up2.commit()
                            _conn_up2.close()
                            st.success("✅ 업데이트 완료")
                            st.rerun()
                        except Exception as _ue:
                            st.error(f"❌ 오류: {_ue}")

            with st.expander("🗑️ 이력 삭제"):
                st.warning(f"**{_sel_bid['notice_no']}** 이력을 삭제하면 복구할 수 없습니다.")
                if st.button(
                    "삭제 확인",
                    key="mb_delete_btn",
                    type="secondary",
                    use_container_width=False,
                ):
                    try:
                        _conn_del = get_connection(DB_PATH)
                        delete_my_bid(_conn_del, _sel_bid["id"])
                        _conn_del.commit()
                        _conn_del.close()
                        st.success("✅ 삭제 완료")
                        st.rerun()
                    except Exception as _de:
                        st.error(f"❌ 오류: {_de}")

        # ── 투찰 이력 차트 ────────────────────────────────────────────────────
        _concluded = [b for b in _my_all if b["status"] in ("won", "lost")]
        if len(_concluded) >= 2:
            st.divider()
            st.subheader("📊 투찰 결과 분석")

            # 투찰가 vs 실제낙찰가 산점도
            _sc_data = [
                b for b in _concluded
                if b.get("my_bid_amount") and b.get("actual_win_amt")
            ]
            if _sc_data:
                _sc_df = pd.DataFrame({
                    "내 투찰가(만원)":  [b["my_bid_amount"] / 10000 for b in _sc_data],
                    "실제 낙찰가(만원)": [b["actual_win_amt"] / 10000 for b in _sc_data],
                    "상태":            [status_order[b["status"]][0] for b in _sc_data],
                    "공고명":          [b.get("notice_name") or b["notice_no"] for b in _sc_data],
                })
                fig_sc = px.scatter(
                    _sc_df,
                    x="실제 낙찰가(만원)",
                    y="내 투찰가(만원)",
                    color="상태",
                    hover_name="공고명",
                    color_discrete_map={
                        status_order["won"][0]: "#2e7d32",
                        status_order["lost"][0]: "#c62828",
                    },
                    title="내 투찰가 vs 실제 낙찰가",
                    template="plotly_white",
                )
                # 45도 기준선 (내 투찰가 = 실제 낙찰가)
                _max_v = max(
                    _sc_df["실제 낙찰가(만원)"].max(),
                    _sc_df["내 투찰가(만원)"].max(),
                )
                fig_sc.add_shape(
                    type="line", x0=0, y0=0, x1=_max_v, y1=_max_v,
                    line=dict(color="gray", dash="dash", width=1),
                )
                fig_sc.update_layout(height=380, margin=dict(t=50, b=40))
                st.plotly_chart(fig_sc, use_container_width=True)

            # 투찰율 분포 (내 투찰 데이터)
            _br_data = [b["my_bid_rate"] for b in _my_all if b.get("my_bid_rate")]
            if _br_data:
                fig_mbr2 = go.Figure()
                fig_mbr2.add_trace(go.Histogram(
                    x=_br_data, nbinsx=20,
                    marker_color="rgba(33,150,243,0.6)",
                    marker_line=dict(color="rgba(33,150,243,0.9)", width=0.5),
                    name="내 투찰율(%)",
                ))
                fig_mbr2.add_vline(
                    x=float(np.mean(_br_data)), line_color="red", line_dash="dash",
                    annotation_text=f"평균 {np.mean(_br_data):.3f}%",
                )
                fig_mbr2.update_layout(
                    title="내 투찰율(%) 분포",
                    xaxis_title="투찰율 (%)",
                    yaxis_title="빈도",
                    height=280, margin=dict(t=50, b=40),
                    template="plotly_white", showlegend=False,
                )
                st.plotly_chart(fig_mbr2, use_container_width=True)


# ──────────────────────────────────────────────────────────────────────────────
# 푸터
# ──────────────────────────────────────────────────────────────────────────────
st.divider()
st.caption("나라장터 공공데이터포털 API 기반 • GradientBoosting Quantile Regression + Monte Carlo • 참고용 추천 시스템")
