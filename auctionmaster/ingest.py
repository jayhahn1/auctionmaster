"""Collection and normalization flow for AuctionMaster."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from auctionmaster.api_client import (
    fetch_award_list,
    fetch_bid_notice_by_no,
    fetch_openg_result_list,
    fetch_reserve_price_detail_by_notice,
)
from auctionmaster.config import DB_PATH, DEFAULT_FILTER_REGIONS
from auctionmaster.db import (
    create_build_run,
    db_session,
    get_db_stats,
    init_db,
    update_build_run,
    upsert_reserve_price,
    upsert_tender,
)
from auctionmaster.features import infer_region

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO 8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _safe_float(value: Any) -> Optional[float]:
    """Parse a float-like value and return `None` on empty or invalid input."""
    if value is None or str(value).strip() in ("", "-"):
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def _safe_int(value: Any) -> Optional[int]:
    parsed = _safe_float(value)
    return int(parsed) if parsed is not None else None


def _str(value: Any) -> Optional[str]:
    if value is None:
        return None
    stripped = str(value).strip()
    return stripped if stripped else None


def _matches_region_filter(record: dict, filter_regions: list[str]) -> bool:
    """
    Return `True` when the record matches any requested region keyword.

    The match checks both the normalized `region` field and the organization name.
    """
    if not filter_regions:
        return True

    region = (record.get("region") or "").strip()
    org_name = (record.get("org_name") or "").strip()
    for keyword in filter_regions:
        if keyword and (keyword in region or keyword in org_name):
            return True
    return False


def normalise_openg_item(item: dict) -> dict:
    """Normalize an opening-result payload into the tender table shape."""
    org_name = _str(item.get("ntceInsttNm"))
    corp_info = _str(item.get("opengCorpInfo"))

    provisional_win_bid = None
    if corp_info and "^" in corp_info:
        parts = corp_info.split("^")
        if len(parts) >= 4:
            provisional_win_bid = _safe_float(parts[3])

    return {
        "notice_no": _str(item.get("bidNtceNo")),
        "notice_ord": _str(item.get("bidNtceOrd")) or "000",
        "notice_name": _str(item.get("bidNtceNm")),
        "org_name": org_name,
        "region": infer_region(org_name),
        "work_type": None,
        "base_amount": None,
        "open_datetime": _str(item.get("opengDt")),
        "est_price": None,
        "win_bid": provisional_win_bid,
        "second_bid": None,
        "bidders_count": _safe_int(item.get("prtcptCnum")),
        "lower_rate": None,
        "openg_corp_info": corp_info,
        "raw_progress": _str(item.get("progrsDivCdNm")),
    }


def normalise_prepar_item(item: dict) -> tuple[dict, dict]:
    """
    Normalize one reserve-price detail row.

    The prepar API returns one row per reserve-price sequence, so this function
    emits both a partial tender record and a reserve-price record.
    """
    notice_no = _str(item.get("bidNtceNo"))
    notice_ord = _str(item.get("bidNtceOrd")) or "000"
    org_name = _str(item.get("ntceInsttNm"))

    tender_partial = {
        "notice_no": notice_no,
        "notice_ord": notice_ord,
        "notice_name": _str(item.get("bidNtceNm")),
        "org_name": org_name,
        "region": infer_region(org_name) if org_name else None,
        "work_type": None,
        "base_amount": _safe_float(item.get("bssamt")),
        "open_datetime": _str(item.get("rlOpengDt")),
        "est_price": _safe_float(item.get("plnprc")),
        "win_bid": None,
        "second_bid": None,
        "bidders_count": None,
        "lower_rate": None,
        "openg_corp_info": None,
        "raw_progress": None,
    }

    reserve_record = {
        "notice_no": notice_no,
        "notice_ord": notice_ord,
        "bid_clsfc_no": _str(item.get("bidClsfcNo")) or "0",
        "rbid_no": _str(item.get("rbidNo")) or "000",
        "seq_no": _safe_int(item.get("compnoRsrvtnPrceSno")),
        "reserve_price": _safe_float(item.get("bsisPlnprc")),
        "is_drawn": 1 if str(item.get("drwtYn", "N")).upper() == "Y" else 0,
        "draw_count": _safe_int(item.get("drwtNum")) or 0,
    }

    return tender_partial, reserve_record


def normalise_award_item(item: dict) -> dict:
    """Normalize an award-result payload into the tender table shape."""
    org_name = _str(item.get("dminsttNm"))
    return {
        "notice_no": _str(item.get("bidNtceNo")),
        "notice_ord": _str(item.get("bidNtceOrd")) or "000",
        "notice_name": _str(item.get("bidNtceNm")),
        "org_name": org_name,
        "region": infer_region(org_name),
        "work_type": None,
        "base_amount": None,
        "open_datetime": _str(item.get("rlOpengDt")),
        "est_price": None,
        "win_bid": _safe_float(item.get("sucsfbidAmt")),
        "second_bid": None,
        "bidders_count": _safe_int(item.get("prtcptCnum")),
        "lower_rate": None,
        "openg_corp_info": None,
        "raw_progress": "opening_closed",
    }


def normalise_bid_notice_item(item: dict) -> dict:
    """Normalize a bid-notice payload used for post-build enrichment."""
    raw_region = _str(item.get("cnstrtsiteRgnNm"))
    org_name = _str(item.get("ntceInsttNm"))
    region = raw_region or infer_region(org_name)

    return {
        "notice_no": _str(item.get("bidNtceNo")),
        "notice_ord": _str(item.get("bidNtceOrd")) or "000",
        "notice_name": _str(item.get("bidNtceNm")),
        "org_name": org_name,
        "region": region,
        "work_type": _str(item.get("mainCnsttyNm")),
        "base_amount": _safe_float(item.get("bssamt")),
        "open_datetime": _str(item.get("opengDt")),
        "est_price": None,
        "win_bid": None,
        "second_bid": None,
        "bidders_count": None,
        "lower_rate": _safe_float(item.get("sucsfbidLwltRate")),
        "openg_corp_info": None,
        "raw_progress": None,
    }


def _date_chunks(start: date, end: date, chunk_days: int = 7):
    """Yield `[start, end]` as inclusive API-friendly date chunks."""
    current = start
    while current <= end:
        chunk_end = min(current + timedelta(days=chunk_days - 1), end)
        yield (
            current.strftime("%Y%m%d") + "0000",
            chunk_end.strftime("%Y%m%d") + "2359",
        )
        current = chunk_end + timedelta(days=1)


def run_build(
    start: date,
    end: date,
    enrich_notices: bool = False,
    chunk_days: int = 7,
    db_path: str = DB_PATH,
    filter_regions: Optional[list[str]] = None,
) -> None:
    """
    Collect and normalize tender data into SQLite for the requested date range.

    The build flow uses opening results to identify relevant notice numbers,
    then fetches reserve-price detail and award information, and optionally
    enriches missing notice metadata.
    """
    region_filters = filter_regions or DEFAULT_FILTER_REGIONS
    if region_filters:
        logger.info("Region filters: %s", region_filters)

    init_db(db_path)
    build_run_id: int | None = None

    total_days = (end - start).days + 1
    with db_session(db_path) as conn:
        build_run_id = create_build_run(
            conn,
            {
                "started_at": _utc_now_iso(),
                "status": "running",
                "db_path": db_path,
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "chunk_days": chunk_days,
                "enrich_notices": 1 if enrich_notices else 0,
                "filter_regions": region_filters,
                "total_days": total_days,
            },
        )

    logger.info(
        "=== build start: %s -> %s (%d days, chunk=%d) ===",
        start.isoformat(),
        end.isoformat(),
        total_days,
        chunk_days,
    )

    grand_totals = {
        "openg": 0,
        "prepar": 0,
        "award": 0,
        "notices": 0,
        "filtered_out": 0,
    }
    try:
        for begin_dt, end_dt in _date_chunks(start, end, chunk_days):
            logger.info("---- processing chunk %s -> %s ----", begin_dt, end_dt)

            saved_notice_nos: set[str] = set()
            opening_count = 0
            opening_skipped = 0
            with db_session(db_path) as conn:
                for item in fetch_openg_result_list(begin_dt, end_dt):
                    record = normalise_openg_item(item)
                    if not record["notice_no"]:
                        continue
                    if not _matches_region_filter(record, region_filters):
                        opening_skipped += 1
                        continue
                    upsert_tender(conn, record)
                    saved_notice_nos.add(record["notice_no"])
                    opening_count += 1
            logger.info(
                "  [opening results] saved=%d skipped_by_region=%d",
                opening_count,
                opening_skipped,
            )
            grand_totals["openg"] += opening_count
            grand_totals["filtered_out"] += opening_skipped

            reserve_tender_count = 0
            reserve_price_count = 0
            if saved_notice_nos:
                logger.info(
                    "  [reserve detail] per-notice fetch start (%d notices)",
                    len(saved_notice_nos),
                )
                with db_session(db_path) as conn:
                    for notice_no in sorted(saved_notice_nos):
                        for item in fetch_reserve_price_detail_by_notice(notice_no):
                            tender_partial, reserve_record = normalise_prepar_item(item)
                            if not tender_partial["notice_no"]:
                                continue
                            upsert_tender(conn, tender_partial)
                            reserve_tender_count += 1
                            if (
                                reserve_record["seq_no"] is not None
                                and reserve_record["reserve_price"] is not None
                            ):
                                upsert_reserve_price(conn, reserve_record)
                                reserve_price_count += 1
            logger.info(
                "  [reserve detail] tender_rows=%d reserve_price_rows=%d notices=%d",
                reserve_tender_count,
                reserve_price_count,
                len(saved_notice_nos),
            )
            grand_totals["prepar"] += reserve_price_count

            award_count = 0
            award_skipped = 0
            with db_session(db_path) as conn:
                for item in fetch_award_list(begin_dt, end_dt):
                    record = normalise_award_item(item)
                    if not record["notice_no"]:
                        continue
                    if not _matches_region_filter(record, region_filters):
                        award_skipped += 1
                        continue
                    upsert_tender(conn, record)
                    award_count += 1
            logger.info(
                "  [award results] saved=%d skipped_by_region=%d",
                award_count,
                award_skipped,
            )
            grand_totals["award"] += award_count
            grand_totals["filtered_out"] += award_skipped

            if enrich_notices and saved_notice_nos:
                notice_count = 0
                logger.info(
                    "  [notice enrichment] per-notice fetch start (%d notices)",
                    len(saved_notice_nos),
                )
                with db_session(db_path) as conn:
                    for notice_no in sorted(saved_notice_nos):
                        for item in fetch_bid_notice_by_no(notice_no, max_retries=1):
                            record = normalise_bid_notice_item(item)
                            if not record.get("notice_no"):
                                continue
                            upsert_tender(conn, record)
                            notice_count += 1
                logger.info(
                    "  [notice enrichment] saved=%d notices=%d",
                    notice_count,
                    len(saved_notice_nos),
                )
                grand_totals["notices"] += notice_count

        logger.info(
            "=== build complete === opening=%d reserve_prices=%d awards=%d notices=%d filtered_out=%d",
            grand_totals["openg"],
            grand_totals["prepar"],
            grand_totals["award"],
            grand_totals["notices"],
            grand_totals["filtered_out"],
        )

        with db_session(db_path) as conn:
            stats = get_db_stats(conn)
            if build_run_id is not None:
                update_build_run(
                    conn,
                    build_run_id,
                    {
                        "completed_at": _utc_now_iso(),
                        "status": "completed",
                        "opening_rows": grand_totals["openg"],
                        "reserve_price_rows": grand_totals["prepar"],
                        "award_rows": grand_totals["award"],
                        "notice_rows": grand_totals["notices"],
                        "filtered_out_rows": grand_totals["filtered_out"],
                        "total_tenders_after": stats["total_tenders"],
                        "tenders_with_est_price_after": stats["tenders_with_est_price"],
                        "tenders_with_win_bid_after": stats["tenders_with_win_bid"],
                        "total_reserve_prices_after": stats["total_reserve_prices"],
                        "open_dt_min_after": stats["open_dt_min"],
                        "open_dt_max_after": stats["open_dt_max"],
                    },
                )
        logger.info(
            "DB summary: tenders=%d est_price_rows=%d win_bid_rows=%d reserve_price_rows=%d date_range=%s ~ %s",
            stats["total_tenders"],
            stats["tenders_with_est_price"],
            stats["tenders_with_win_bid"],
            stats["total_reserve_prices"],
            stats["open_dt_min"],
            stats["open_dt_max"],
        )
    except Exception as exc:
        if build_run_id is not None:
            try:
                with db_session(db_path) as conn:
                    update_build_run(
                        conn,
                        build_run_id,
                        {
                            "completed_at": _utc_now_iso(),
                            "status": "failed",
                            "opening_rows": grand_totals["openg"],
                            "reserve_price_rows": grand_totals["prepar"],
                            "award_rows": grand_totals["award"],
                            "notice_rows": grand_totals["notices"],
                            "filtered_out_rows": grand_totals["filtered_out"],
                            "error_message": str(exc)[:2000],
                        },
                    )
            except Exception:
                logger.exception("Could not persist build failure metadata.")
        raise
