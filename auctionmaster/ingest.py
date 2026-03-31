"""
ingest.py
=========
?곗씠???섏쭛 ?뚯씠?꾨씪??

?섏쭛 ?먮쫫 (?좎쭨 援ш컙 ?⑥쐞):
  Step 1. getOpengResultListInfoCnstwk (媛쒖같?쇱떆 湲곗?)
          ??媛쒖같寃곌낵 怨듭궗 紐⑸줉 ?섏쭛 (怨듦퀬踰덊샇, 湲곌?紐? 李멸??? 媛쒖같?낆껜?뺣낫 ??
          ???꾪꽣 ?곸슜 ??寃쎄린 怨듦퀬踰덊샇 紐⑸줉??硫붾え由ъ뿉 ?좎?
  Step 2. getOpengResultListInfoCnstwkPreparPcDetail (怨듦퀬踰덊샇蹂?inqryDiv=2)
          ???덈퉬媛寃⑹긽???섏쭛 (?덉젙媛寃? 湲곗큹湲덉븸, ?덈퉬媛寃?15嫄?
          ???좎쭨踰붿쐞 ?꾧뎅議고쉶(援? ???Step 1 寃쎄린 怨듦퀬踰덊샇留?媛쒕퀎 議고쉶 (???鍮좊쫫)
  Step 3. getScsbidListSttusCnstwk (媛쒖같?쇱떆 湲곗?)
          ???숈같?뺣낫 ?섏쭛 (理쒖쥌?숈같湲덉븸, ?숈같瑜?
  Step 4. (?듭뀡) getBidPblancListInfoCnstwk (?깅줉?쇱떆 湲곗?)
          ???낆같怨듦퀬 怨듭궗 紐⑸줉 ?섏쭛 (怨듭궗?꾩옣吏?? 二쇨났醫낅챸, ?숈같?섑븳??蹂댁셿)

?좎쭨 泥?겕: ??⑸웾 ?곗씠?곕? ?꾪빐 ?좎쭨 援ш컙??chunk_days ?⑥쐞濡?遺꾪븷 泥섎━?⑸땲??
           7???⑥쐞 沅뚯옣 (API totalCount 珥덇낵 諛⑹?).
"""

import logging
from datetime import date, timedelta
from typing import Any, Optional

from auctionmaster.api_client import (
    fetch_award_list,
    fetch_bid_notice_by_no,
    fetch_bid_notice_list,
    fetch_openg_result_list,
    fetch_reserve_price_detail_by_notice,
)
from auctionmaster.config import DB_PATH, DEFAULT_FILTER_REGIONS
from auctionmaster.db import db_session, get_db_stats, init_db, upsert_reserve_price, upsert_tender
from auctionmaster.features import infer_region

logger = logging.getLogger(__name__)


# ??? ?좏떥 ?????????????????????????????????????????????????????????????????????

def _safe_float(value: Any) -> Optional[float]:
    """?レ옄 蹂?????ㅽ뙣 ??None 諛섑솚."""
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


# ??? ?꾪꽣 ?ы띁 ???????????????????????????????????????????????????????????????

def _matches_region_filter(record: dict, filter_regions: list) -> bool:
    """
    吏???꾪꽣 ?먯젙.
    filter_regions 媛 鍮꾩뼱 ?덉쑝硫??꾩껜 ?듦낵.
    record ??region ?먮뒗 org_name ???꾪꽣 ?ㅼ썙??以??섎굹瑜??ы븿?섎㈃ True.

    ?? filter_regions=["寃쎄린"] ?대㈃ region="寃쎄린" ?먮뒗 org_name="寃쎄린??愿묒＜?쒖껌" 紐⑤몢 ?듦낵.
    """
    if not filter_regions:
        return True
    region   = (record.get("region")   or "").strip()
    org_name = (record.get("org_name") or "").strip()
    for kw in filter_regions:
        if kw and (kw in region or kw in org_name):
            return True
    return False


# ??? ?꾨뱶 ?뺢퇋????????????????????????????????????????????????????????????????

def normalise_openg_item(item: dict) -> dict:
    """
    媛쒖같寃곌낵 怨듭궗 紐⑸줉 API ?묐떟 ??tenders ?ㅽ궎留?

    opengCorpInfo ?뺤떇: "?낆껜紐??ъ뾽?먮쾲????쒖옄紐??ъ같湲덉븸^?ъ같??
    ??1?쒖쐞 ?ъ같湲덉븸??win_bid ?꾨낫濡????(?숈같?뺣낫 API 媛믪쑝濡??섏쨷????뼱?)
    """
    org = _str(item.get("ntceInsttNm"))
    corp_info = _str(item.get("opengCorpInfo"))

    # opengCorpInfo?먯꽌 1?쒖쐞 ?ъ같湲덉븸 異붿텧 (?꾩떆)
    provisional_win_bid = None
    if corp_info and "^" in corp_info and corp_info != "?숈같?덉젙???ㅼ닔":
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
    ?덈퉬媛寃⑹긽??API ?묐떟 ??(tenders 遺遺??덉퐫?? reserve_prices ?덉퐫??.

    API???덈퉬媛寃?1嫄대떦 1 row瑜?諛섑솚?섎?濡?
    媛숈? 怨듦퀬??plnprc/bssamt??紐⑤뱺 row??諛섎났 ?ы븿?⑸땲??
    """
    notice_no  = _str(item.get("bidNtceNo"))
    notice_ord = _str(item.get("bidNtceOrd")) or "000"
    org        = _str(item.get("ntceInsttNm"))  # ??API?먮뒗 ?놁쓣 ???덉쓬

    tender_partial = {
        "notice_no":       notice_no,
        "notice_ord":      notice_ord,
        "notice_name":     _str(item.get("bidNtceNm")),
        "org_name":        org,
        "region":          infer_region(org) if org else None,
        "work_type":       None,
        "base_amount":     _safe_float(item.get("bssamt")),    # 湲곗큹湲덉븸
        "open_datetime":   _str(item.get("rlOpengDt")),        # ?ㅺ컻李곗씪??
        "est_price":       _safe_float(item.get("plnprc")),    # ?덉젙媛寃????듭떖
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
        "seq_no":       _safe_int(item.get("compnoRsrvtnPrceSno")),   # 蹂듭닔?덇??쒕쾲
        "reserve_price":_safe_float(item.get("bsisPlnprc")),          # 湲곗큹?덉젙媛寃?
        "is_drawn":     1 if str(item.get("drwtYn", "N")).upper() == "Y" else 0,
        "draw_count":   _safe_int(item.get("drwtNum")) or 0,
    }

    return tender_partial, reserve_rec


def normalise_award_item(item: dict) -> dict:
    """
    ?숈같?뺣낫 怨듭궗 API ?묐떟 ??tenders 遺遺??덉퐫??
    sucsfbidAmt(理쒖쥌?숈같湲덉븸)媛 win_bid???뺥솗??媛믪엯?덈떎.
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
        "win_bid":         _safe_float(item.get("sucsfbidAmt")),     # 理쒖쥌?숈같湲덉븸
        "second_bid":      None,
        "bidders_count":   _safe_int(item.get("prtcptCnum")),
        "lower_rate":      None,
        "openg_corp_info": None,
        "raw_progress":    "媛쒖같?꾨즺",
    }


def normalise_bid_notice_item(item: dict) -> dict:
    """
    ?낆같怨듦퀬 怨듭궗 API ?묐떟 ??tenders 遺遺??덉퐫??(enrichment??.
    cnstrtsiteRgnNm, mainCnsttyNm, sucsfbidLwltRate瑜?蹂댁셿?⑸땲??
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
        "base_amount":     _safe_float(item.get("bssamt")),     # 湲곗큹湲덉븸 ??異붽?
        "open_datetime":   _str(item.get("opengDt")),
        "est_price":       None,
        "win_bid":         None,
        "second_bid":      None,
        "bidders_count":   None,
        "lower_rate":      _safe_float(item.get("sucsfbidLwltRate")),
        "openg_corp_info": None,
        "raw_progress":    None,
    }


# ??? ?좎쭨 泥?겕 ?앹꽦 ???????????????????????????????????????????????????????????

def _date_chunks(start: date, end: date, chunk_days: int = 7):
    """
    [start, end] ?좎쭨 援ш컙??chunk_days ?⑥쐞濡?遺꾪븷?섍퀬
    媛?泥?겕瑜?(bgn_dt, end_dt) 臾몄옄???쒗뵆 ("YYYYMMDDHHMM") 濡?yield?⑸땲??
    """
    cur = start
    while cur <= end:
        chunk_end = min(cur + timedelta(days=chunk_days - 1), end)
        yield (
            cur.strftime("%Y%m%d") + "0000",
            chunk_end.strftime("%Y%m%d") + "2359",
        )
        cur = chunk_end + timedelta(days=1)


# ??? 硫붿씤 ?섏쭛 ?⑥닔 ???????????????????????????????????????????????????????????

def run_build(
    start: date,
    end: date,
    enrich_notices: bool = False,
    chunk_days: int = 7,
    db_path: str = DB_PATH,
    filter_regions: Optional[list] = None,
) -> None:
    """
    [start, end] 湲곌컙??怨듭궗 ?낆같 ?곗씠?곕? ?섏쭛?섏뿬 SQLite????ν빀?덈떎.

    Parameters
    ----------
    start          : ?섏쭛 ?쒖옉??
    end            : ?섏쭛 醫낅즺??(?ы븿)
    enrich_notices : True?대㈃ ?낆같怨듦퀬 API瑜?異붽? ?몄텧?섏뿬 吏??怨듭쥌/?섑븳??蹂댁셿
    chunk_days     : ?좎쭨 泥?겕 ?ш린 (湲곕낯 7??
    db_path        : SQLite ?뚯씪 寃쎈줈
    filter_regions : 吏???ㅼ썙??紐⑸줉 (?? ["寃쎄린"]).
                     None ?먮뒗 鍮?由ъ뒪?몄씠硫??꾩껜 ???
                     region ?먮뒗 org_name ???ㅼ썙?쒓? ?ы븿???덉퐫?쒕쭔 ??ν빀?덈떎.
                     ??怨듭쥌(work_type) ?꾪꽣??enrich_notices=True ??train ?④퀎?먯꽌
                       --filter-work-type ?쇰줈 ?곸슜?섏꽭??
    """
    flt = filter_regions or DEFAULT_FILTER_REGIONS
    if flt:
        logger.info("吏???꾪꽣 ?곸슜: %s", flt)

    init_db(db_path)

    total_days = (end - start).days + 1
    logger.info(
        "=== build ?쒖옉: %s ??%s (%d?? chunk=%d?? ===",
        start.isoformat(), end.isoformat(), total_days, chunk_days,
    )

    grand_totals = {"openg": 0, "prepar": 0, "award": 0, "notices": 0,
                    "filtered_out": 0}

    for bgn_dt, end_dt in _date_chunks(start, end, chunk_days):
        logger.info("?? 泥?겕 泥섎━: %s ??%s ??", bgn_dt, end_dt)

        # ?? Step 1: 媛쒖같寃곌낵 怨듭궗 紐⑸줉 ??????????????????????????????????????
        # ??λ맂 怨듦퀬踰덊샇瑜?Step 2 ?먯꽌 ?ъ궗?⑺븯湲??꾪빐 ?섏쭛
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
        logger.info("  [媛쒖같寃곌낵] %d嫄????(?꾪꽣 ?쒖쇅: %d嫄?", cnt, skip)
        grand_totals["openg"] += cnt
        grand_totals["filtered_out"] += skip

        # ?? Step 2: ?덈퉬媛寃⑹긽????怨듦퀬踰덊샇蹂?媛쒕퀎 議고쉶 ?????????????????????
        # ???좎쭨踰붿쐞 ?꾧뎅議고쉶(?꾧뎅 23,000+嫄??섏씠吏?ㅼ씠?? ???
        #   Step 1 ?먯꽌 ??λ맂 寃쎄린 怨듦퀬踰덊샇留?媛쒕퀎 議고쉶(inqryDiv=2)?⑸땲??
        #   ???꾧뎅 231 ?섏씠吏 vs 寃쎄린 怨듦퀬 282嫄? API ?몄텧 ??鍮꾩듂?섏?留?
        #     ?묐떟???덉퐫???섍? ?곸뼱(~15嫄? 珥??꾩넚?됱씠 ???以꾩뼱 鍮좊쫭?덈떎.
        cnt_tender = cnt_reserve = 0
        if saved_notice_nos:
            logger.info(
                "  [reserve detail] per-notice fetch start (%d notices)",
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
            "  [?덈퉬媛寃⑹긽?? tender=%d嫄? reserve_price=%d嫄????"
            "(怨듦퀬踰덊샇蹂?議고쉶 %d媛?",
            cnt_tender, cnt_reserve, len(saved_notice_nos),
        )
        grand_totals["prepar"] += cnt_reserve

        # ?? Step 3: ?숈같?뺣낫 ????????????????????????????????????????????????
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
        logger.info("  [?숈같?뺣낫] %d嫄????(?꾪꽣 ?쒖쇅: %d嫄?", cnt, skip)
        grand_totals["award"] += cnt
        grand_totals["filtered_out"] += skip

        # ?? Step 4 (?좏깮): ?낆같怨듦퀬 怨듭궗 紐⑸줉 enrichment ??????????????????
        # ???좎쭨踰붿쐞 諛⑹떇(?깅줉?쇱떆) ???Step 1 ?먯꽌 ?섏쭛??怨듦퀬踰덊샇蹂?媛쒕퀎 議고쉶.
        #   ?댁쑀: ?낆같怨듦퀬??媛쒖같?쇰낫???섏＜~?섍컻???꾩뿉 ?깅줉?섎?濡?
        #         媛쒖같??湲곗? ?좎쭨踰붿쐞濡?議고쉶?섎㈃ 留ㅼ묶 ?ㅽ뙣(work_type=NULL) 諛쒖깮.
        if enrich_notices and saved_notice_nos:
            cnt = 0
            logger.info(
                "  [notice enrichment] per-notice fetch start (%d notices)",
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
            logger.info(
                "  [notice enrichment] saved %d rows across %d notices",
                cnt,
                len(saved_notice_nos),
            )
            grand_totals["notices"] += cnt

    # ?? 理쒖쥌 ?듦퀎 ?????????????????????????????????????????????????????????
    logger.info(
        "=== build ?꾨즺 ===  媛쒖같寃곌낵=%d  ?덈퉬媛寃?%d  ?숈같=%d  怨듦퀬enrichment=%d  "
        "(吏??븘???쒖쇅 ?⑷퀎: %d嫄?",
        grand_totals["openg"],
        grand_totals["prepar"],
        grand_totals["award"],
        grand_totals["notices"],
        grand_totals["filtered_out"],
    )

    # DB ?꾪솴 ?붿빟 異쒕젰
    with db_session(db_path) as conn:
        stats = get_db_stats(conn)
    logger.info(
        "DB ?꾪솴: 珥?怨듦퀬=%d  ?덉젙媛寃⑸낫??%d  ?숈같湲덉븸蹂댁쑀=%d  "
        "?덈퉬媛寃?%d  湲곌컙=%s ~ %s",
        stats["total_tenders"],
        stats["tenders_with_est_price"],
        stats["tenders_with_win_bid"],
        stats["total_reserve_prices"],
        stats["open_dt_min"],
        stats["open_dt_max"],
    )

