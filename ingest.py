"""
ingest.py
=========
데이터 수집 파이프라인.

수집 흐름 (날짜 구간 단위):
  Step 1. getOpengResultListInfoCnstwk (개찰일시 기준)
          → 개찰결과 공사 목록 수집 (공고번호, 기관명, 참가수, 개찰업체정보 등)
          → 필터 적용 후 경기 공고번호 목록을 메모리에 유지
  Step 2. getOpengResultListInfoCnstwkPreparPcDetail (공고번호별 inqryDiv=2)
          → 예비가격상세 수집 (예정가격, 기초금액, 예비가격 15건)
          ★ 날짜범위 전국조회(구) 대신 Step 1 경기 공고번호만 개별 조회 (대폭 빠름)
  Step 3. getScsbidListSttusCnstwk (개찰일시 기준)
          → 낙찰정보 수집 (최종낙찰금액, 낙찰률)
  Step 4. (옵션) getBidPblancListInfoCnstwk (등록일시 기준)
          → 입찰공고 공사 목록 수집 (공사현장지역, 주공종명, 낙찰하한율 보완)

날짜 청크: 대용량 데이터를 위해 날짜 구간을 chunk_days 단위로 분할 처리합니다.
           7일 단위 권장 (API totalCount 초과 방지).
"""

import logging
from datetime import date, timedelta
from typing import Any, Optional

from api_client import (
    fetch_award_list,
    fetch_bid_notice_by_no,
    fetch_bid_notice_list,
    fetch_openg_result_list,
    fetch_reserve_price_detail_by_notice,
)
from config import DB_PATH, DEFAULT_FILTER_REGIONS
from db import db_session, get_db_stats, init_db, upsert_reserve_price, upsert_tender
from features import infer_region

logger = logging.getLogger(__name__)


# ─── 유틸 ─────────────────────────────────────────────────────────────────────

def _safe_float(value: Any) -> Optional[float]:
    """숫자 변환 – 실패 시 None 반환."""
    if value is None or str(value).strip() in ("", "-"):
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def _safe_int(value: Any) -> Optional[int]:
    v = _safe_float(value)
    return int(v) if v is not None else None


def _str(value: Any) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    return s if s else None


# ─── 필터 헬퍼 ───────────────────────────────────────────────────────────────

def _matches_region_filter(record: dict, filter_regions: list) -> bool:
    """
    지역 필터 판정.
    filter_regions 가 비어 있으면 전체 통과.
    record 의 region 또는 org_name 이 필터 키워드 중 하나를 포함하면 True.

    예: filter_regions=["경기"] 이면 region="경기" 또는 org_name="경기도 광주시청" 모두 통과.
    """
    if not filter_regions:
        return True
    region   = (record.get("region")   or "").strip()
    org_name = (record.get("org_name") or "").strip()
    for kw in filter_regions:
        if kw and (kw in region or kw in org_name):
            return True
    return False


# ─── 필드 정규화 ──────────────────────────────────────────────────────────────

def normalise_openg_item(item: dict) -> dict:
    """
    개찰결과 공사 목록 API 응답 → tenders 스키마.

    opengCorpInfo 형식: "업체명^사업자번호^대표자명^투찰금액^투찰율"
    → 1순위 투찰금액을 win_bid 후보로 저장 (낙찰정보 API 값으로 나중에 덮어씀)
    """
    org = _str(item.get("ntceInsttNm"))
    corp_info = _str(item.get("opengCorpInfo"))

    # opengCorpInfo에서 1순위 투찰금액 추출 (임시)
    provisional_win_bid = None
    if corp_info and "^" in corp_info and corp_info != "낙찰예정자 다수":
        parts = corp_info.split("^")
        if len(parts) >= 4:
            provisional_win_bid = _safe_float(parts[3])

    return {
        "notice_no":       _str(item.get("bidNtceNo")),
        "notice_ord":      _str(item.get("bidNtceOrd")) or "000",
        "notice_name":     _str(item.get("bidNtceNm")),
        "org_name":        org,
        "region":          infer_region(org),
        "work_type":       None,
        "base_amount":     None,
        "open_datetime":   _str(item.get("opengDt")),
        "est_price":       None,
        "win_bid":         provisional_win_bid,
        "second_bid":      None,
        "bidders_count":   _safe_int(item.get("prtcptCnum")),
        "lower_rate":      None,
        "openg_corp_info": corp_info,
        "raw_progress":    _str(item.get("progrsDivCdNm")),
    }


def normalise_prepar_item(item: dict) -> tuple[dict, dict]:
    """
    예비가격상세 API 응답 → (tenders 부분 레코드, reserve_prices 레코드).

    API는 예비가격 1건당 1 row를 반환하므로,
    같은 공고의 plnprc/bssamt는 모든 row에 반복 포함됩니다.
    """
    notice_no  = _str(item.get("bidNtceNo"))
    notice_ord = _str(item.get("bidNtceOrd")) or "000"
    org        = _str(item.get("ntceInsttNm"))  # 이 API에는 없을 수 있음

    tender_partial = {
        "notice_no":       notice_no,
        "notice_ord":      notice_ord,
        "notice_name":     _str(item.get("bidNtceNm")),
        "org_name":        org,
        "region":          infer_region(org) if org else None,
        "work_type":       None,
        "base_amount":     _safe_float(item.get("bssamt")),    # 기초금액
        "open_datetime":   _str(item.get("rlOpengDt")),        # 실개찰일시
        "est_price":       _safe_float(item.get("plnprc")),    # 예정가격 ← 핵심
        "win_bid":         None,
        "second_bid":      None,
        "bidders_count":   None,
        "lower_rate":      None,
        "openg_corp_info": None,
        "raw_progress":    None,
    }

    reserve_rec = {
        "notice_no":    notice_no,
        "notice_ord":   notice_ord,
        "bid_clsfc_no": _str(item.get("bidClsfcNo")) or "0",
        "rbid_no":      _str(item.get("rbidNo")) or "000",
        "seq_no":       _safe_int(item.get("compnoRsrvtnPrceSno")),   # 복수예가순번
        "reserve_price":_safe_float(item.get("bsisPlnprc")),          # 기초예정가격
        "is_drawn":     1 if str(item.get("drwtYn", "N")).upper() == "Y" else 0,
        "draw_count":   _safe_int(item.get("drwtNum")) or 0,
    }

    return tender_partial, reserve_rec


def normalise_award_item(item: dict) -> dict:
    """
    낙찰정보 공사 API 응답 → tenders 부분 레코드.
    sucsfbidAmt(최종낙찰금액)가 win_bid의 정확한 값입니다.
    """
    org = _str(item.get("dminsttNm"))
    return {
        "notice_no":       _str(item.get("bidNtceNo")),
        "notice_ord":      _str(item.get("bidNtceOrd")) or "000",
        "notice_name":     _str(item.get("bidNtceNm")),
        "org_name":        org,
        "region":          infer_region(org),
        "work_type":       None,
        "base_amount":     None,
        "open_datetime":   _str(item.get("rlOpengDt")),
        "est_price":       None,
        "win_bid":         _safe_float(item.get("sucsfbidAmt")),     # 최종낙찰금액
        "second_bid":      None,
        "bidders_count":   _safe_int(item.get("prtcptCnum")),
        "lower_rate":      None,
        "openg_corp_info": None,
        "raw_progress":    "개찰완료",
    }


def normalise_bid_notice_item(item: dict) -> dict:
    """
    입찰공고 공사 API 응답 → tenders 부분 레코드 (enrichment용).
    cnstrtsiteRgnNm, mainCnsttyNm, sucsfbidLwltRate를 보완합니다.
    """
    raw_region = _str(item.get("cnstrtsiteRgnNm"))
    org        = _str(item.get("ntceInsttNm"))
    region     = raw_region or infer_region(org)

    return {
        "notice_no":       _str(item.get("bidNtceNo")),
        "notice_ord":      _str(item.get("bidNtceOrd")) or "000",
        "notice_name":     _str(item.get("bidNtceNm")),
        "org_name":        org,
        "region":          region,
        "work_type":       _str(item.get("mainCnsttyNm")),
        "base_amount":     _safe_float(item.get("bssamt")),     # 기초금액 ← 추가
        "open_datetime":   _str(item.get("opengDt")),
        "est_price":       None,
        "win_bid":         None,
        "second_bid":      None,
        "bidders_count":   None,
        "lower_rate":      _safe_float(item.get("sucsfbidLwltRate")),
        "openg_corp_info": None,
        "raw_progress":    None,
    }


# ─── 날짜 청크 생성 ───────────────────────────────────────────────────────────

def _date_chunks(start: date, end: date, chunk_days: int = 7):
    """
    [start, end] 날짜 구간을 chunk_days 단위로 분할하고
    각 청크를 (bgn_dt, end_dt) 문자열 튜플 ("YYYYMMDDHHMM") 로 yield합니다.
    """
    cur = start
    while cur <= end:
        chunk_end = min(cur + timedelta(days=chunk_days - 1), end)
        yield (
            cur.strftime("%Y%m%d") + "0000",
            chunk_end.strftime("%Y%m%d") + "2359",
        )
        cur = chunk_end + timedelta(days=1)


# ─── 메인 수집 함수 ───────────────────────────────────────────────────────────

def run_build(
    start: date,
    end: date,
    enrich_notices: bool = False,
    chunk_days: int = 7,
    db_path: str = DB_PATH,
    filter_regions: Optional[list] = None,
) -> None:
    """
    [start, end] 기간의 공사 입찰 데이터를 수집하여 SQLite에 저장합니다.

    Parameters
    ----------
    start          : 수집 시작일
    end            : 수집 종료일 (포함)
    enrich_notices : True이면 입찰공고 API를 추가 호출하여 지역/공종/하한율 보완
    chunk_days     : 날짜 청크 크기 (기본 7일)
    db_path        : SQLite 파일 경로
    filter_regions : 지역 키워드 목록 (예: ["경기"]).
                     None 또는 빈 리스트이면 전체 저장.
                     region 또는 org_name 에 키워드가 포함된 레코드만 저장합니다.
                     ※ 공종(work_type) 필터는 enrich_notices=True 후 train 단계에서
                       --filter-work-type 으로 적용하세요.
    """
    flt = filter_regions or DEFAULT_FILTER_REGIONS
    if flt:
        logger.info("지역 필터 적용: %s", flt)

    init_db(db_path)

    total_days = (end - start).days + 1
    logger.info(
        "=== build 시작: %s → %s (%d일, chunk=%d일) ===",
        start.isoformat(), end.isoformat(), total_days, chunk_days,
    )

    grand_totals = {"openg": 0, "prepar": 0, "award": 0, "notices": 0,
                    "filtered_out": 0}

    for bgn_dt, end_dt in _date_chunks(start, end, chunk_days):
        logger.info("── 청크 처리: %s – %s ──", bgn_dt, end_dt)

        # ── Step 1: 개찰결과 공사 목록 ──────────────────────────────────────
        # 저장된 공고번호를 Step 2 에서 재사용하기 위해 수집
        saved_notice_nos: set[str] = set()
        cnt = skip = 0
        with db_session(db_path) as conn:
            for item in fetch_openg_result_list(bgn_dt, end_dt):
                rec = normalise_openg_item(item)
                if not rec["notice_no"]:
                    continue
                if not _matches_region_filter(rec, flt):
                    skip += 1
                    continue
                upsert_tender(conn, rec)
                saved_notice_nos.add(rec["notice_no"])
                cnt += 1
        logger.info("  [개찰결과] %d건 저장 (필터 제외: %d건)", cnt, skip)
        grand_totals["openg"] += cnt
        grand_totals["filtered_out"] += skip

        # ── Step 2: 예비가격상세 – 공고번호별 개별 조회 ─────────────────────
        # ★ 날짜범위 전국조회(전국 23,000+건 페이지네이션) 대신
        #   Step 1 에서 저장된 경기 공고번호만 개별 조회(inqryDiv=2)합니다.
        #   → 전국 231 페이지 vs 경기 공고 282건: API 호출 수 비슷하지만
        #     응답당 레코드 수가 적어(~15건) 총 전송량이 대폭 줄어 빠릅니다.
        cnt_tender = cnt_reserve = 0
        if saved_notice_nos:
            logger.info(
                "  [예비가격상세] 공고번호별 조회 시작 (%d개 공고) …",
                len(saved_notice_nos),
            )
            with db_session(db_path) as conn:
                for notice_no in sorted(saved_notice_nos):
                    for item in fetch_reserve_price_detail_by_notice(notice_no):
                        tender_partial, reserve_rec = normalise_prepar_item(item)
                        if not tender_partial["notice_no"]:
                            continue
                        upsert_tender(conn, tender_partial)
                        cnt_tender += 1
                        if (reserve_rec["seq_no"] is not None
                                and reserve_rec["reserve_price"] is not None):
                            upsert_reserve_price(conn, reserve_rec)
                            cnt_reserve += 1
        logger.info(
            "  [예비가격상세] tender=%d건, reserve_price=%d건 저장 "
            "(공고번호별 조회 %d개)",
            cnt_tender, cnt_reserve, len(saved_notice_nos),
        )
        grand_totals["prepar"] += cnt_reserve

        # ── Step 3: 낙찰정보 ────────────────────────────────────────────────
        cnt = skip = 0
        with db_session(db_path) as conn:
            for item in fetch_award_list(bgn_dt, end_dt):
                rec = normalise_award_item(item)
                if not rec["notice_no"]:
                    continue
                if not _matches_region_filter(rec, flt):
                    skip += 1
                    continue
                upsert_tender(conn, rec)
                cnt += 1
        logger.info("  [낙찰정보] %d건 저장 (필터 제외: %d건)", cnt, skip)
        grand_totals["award"] += cnt
        grand_totals["filtered_out"] += skip

        # ── Step 4 (선택): 입찰공고 공사 목록 enrichment ──────────────────
        # ★ 날짜범위 방식(등록일시) 대신 Step 1 에서 수집한 공고번호별 개별 조회.
        #   이유: 입찰공고는 개찰일보다 수주~수개월 전에 등록되므로,
        #         개찰일 기준 날짜범위로 조회하면 매칭 실패(work_type=NULL) 발생.
        if enrich_notices and saved_notice_nos:
            cnt = 0
            logger.info(
                "  [입찰공고 enrichment] 공고번호별 조회 시작 (%d개) …",
                len(saved_notice_nos),
            )
            with db_session(db_path) as conn:
                for notice_no in sorted(saved_notice_nos):
                    for item in fetch_bid_notice_by_no(notice_no, max_retries=1):
                        rec = normalise_bid_notice_item(item)
                        if not rec.get("notice_no"):
                            continue
                        upsert_tender(conn, rec)
                        cnt += 1
            logger.info("  [입찰공고 enrichment] %d건 저장 (공고번호별 %d개)", cnt, len(saved_notice_nos))
            grand_totals["notices"] += cnt

    # ── 최종 통계 ─────────────────────────────────────────────────────────
    logger.info(
        "=== build 완료 ===  개찰결과=%d  예비가격=%d  낙찰=%d  공고enrichment=%d  "
        "(지역필터 제외 합계: %d건)",
        grand_totals["openg"],
        grand_totals["prepar"],
        grand_totals["award"],
        grand_totals["notices"],
        grand_totals["filtered_out"],
    )

    # DB 현황 요약 출력
    with db_session(db_path) as conn:
        stats = get_db_stats(conn)
    logger.info(
        "DB 현황: 총 공고=%d  예정가격보유=%d  낙찰금액보유=%d  "
        "예비가격=%d  기간=%s ~ %s",
        stats["total_tenders"],
        stats["tenders_with_est_price"],
        stats["tenders_with_win_bid"],
        stats["total_reserve_prices"],
        stats["open_dt_min"],
        stats["open_dt_max"],
    )
