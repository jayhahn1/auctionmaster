"""
api_client.py
=============
나라장터 OpenAPI HTTP 클라이언트.

특징:
  - 지수 백오프(exponential backoff) 재시도
  - JSON 응답 파싱 (type=json 파라미터 사용)
  - XML 응답 폴백 파싱
  - 페이지네이션 자동 처리 (totalCount 기반)
  - 30 tps 초과 방지를 위한 요청 간격 제어
  - 응답 resultCode 검사 및 경고

API 응답 구조 (JSON):
  {
    "response": {
      "header": {"resultCode": "00", "resultMsg": "정상"},
      "body": {
        "items": {"item": [{...}, ...]},   ← 복수 건
        "numOfRows": 100,
        "pageNo": 1,
        "totalCount": 374
      }
    }
  }
"""

import json
import logging
import time
import xml.etree.ElementTree as ET
from typing import Any, Generator, Optional

import requests

from config import (
    API_KEY,
    BID_NOTICE_BASE_URL,
    BID_RESULT_BASE_URL,
    MAX_RETRIES,
    OP_AWARD_CNSTWK,
    OP_BID_BASIS_CNSTWK,
    OP_BID_CNSTWK,
    OP_OPENG_CNSTWK,
    OP_PREPAR_CNSTWK,
    PAGE_SIZE,
    RATE_LIMIT_DELAY,
    REQUEST_TIMEOUT,
    RETRY_BACKOFF_BASE,
)

logger = logging.getLogger(__name__)


# ─── 응답 파싱 헬퍼 ───────────────────────────────────────────────────────────

def _xml_to_dict(element: ET.Element) -> Any:
    """ElementTree Element를 dict/list/str로 변환합니다."""
    children = list(element)
    if not children:
        return element.text or ""
    # 동일 태그 이름이 여러 개면 list로
    tags = [c.tag for c in children]
    if len(tags) != len(set(tags)):
        # 중복 태그 → list
        result: dict[str, Any] = {}
        for child in children:
            key = child.tag
            val = _xml_to_dict(child)
            if key in result:
                if not isinstance(result[key], list):
                    result[key] = [result[key]]
                result[key].append(val)
            else:
                result[key] = val
        return result
    return {child.tag: _xml_to_dict(child) for child in children}


def _parse_xml_response(text: str) -> Optional[dict]:
    """XML 응답 텍스트를 dict로 변환합니다."""
    try:
        root = ET.fromstring(text)
        return _xml_to_dict(root)
    except ET.ParseError as exc:
        logger.error("XML parse error: %s | text[:200]=%s", exc, text[:200])
        return None


def _extract_body(data: dict) -> Optional[dict]:
    """
    JSON 응답 봉투(envelope)에서 body를 꺼냅니다.
    지원 형식:
      {"response": {"header": ..., "body": ...}}
      {"header": ..., "body": ...}           ← 일부 엔드포인트
    """
    if "response" in data:
        data = data["response"]
    header = data.get("header", {})
    code   = str(header.get("resultCode", "")).strip()
    msg    = header.get("resultMsg", "")

    if code not in ("00", "0"):
        logger.warning("API resultCode=%s resultMsg=%s", code, msg)
        # 30 = 서비스 오류, 99 = 일시 중지 → 재시도 대상으로 None 반환
        if code in ("30", "99", "12"):
            return None

    return data.get("body", {})


def _extract_items(body: dict) -> list[dict]:
    """
    body.items 를 list[dict] 로 정규화합니다.

    API 응답 구조는 버전/엔드포인트에 따라 두 가지 형태가 존재합니다:
      형태 A (현재 JSON):  body["items"] = [{...}, ...]          ← 직접 list
      형태 B (XML 변환):   body["items"] = {"item": [{...},...]} ← 중첩 dict
    양쪽을 모두 처리합니다.
    """
    if not body:
        return []
    items_node = body.get("items")
    if not items_node:
        return []

    # 형태 A: items가 이미 list
    if isinstance(items_node, list):
        return [i for i in items_node if isinstance(i, dict)]

    # 형태 B: items가 dict → .item 키 접근
    if isinstance(items_node, dict):
        raw = items_node.get("item", [])
        if isinstance(raw, dict):
            return [raw]
        if isinstance(raw, list):
            return [i for i in raw if isinstance(i, dict)]

    return []


# ─── 핵심 HTTP 요청 ───────────────────────────────────────────────────────────

def _request_with_retry(
    url: str,
    params: dict,
    max_retries: Optional[int] = None,
) -> Optional[dict]:
    """
    지수 백오프 재시도를 포함한 GET 요청.
    성공 시 파싱된 dict, 실패 시 None을 반환합니다.

    Parameters
    ----------
    max_retries : 재시도 횟수 상한 (None이면 config.MAX_RETRIES 사용).
                  공고번호별 단건 조회처럼 데이터 미존재가 정상인 경우 1을 전달하면
                  실패 즉시 포기하여 대기 시간 낭비를 방지합니다.
    """
    retries = MAX_RETRIES if max_retries is None else max_retries

    # ServiceKey와 type은 항상 포함
    full_params = {**params, "ServiceKey": API_KEY, "type": "json"}

    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(url, params=full_params, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()

            content_type = resp.headers.get("Content-Type", "").lower()

            # ── JSON 파싱 시도 ───────────────────────────────────────────────
            try:
                data = resp.json()
                return data
            except (json.JSONDecodeError, ValueError):
                pass

            # ── XML 폴백 ─────────────────────────────────────────────────────
            if "xml" in content_type or resp.text.lstrip().startswith("<"):
                logger.debug("Falling back to XML parser for %s", url)
                parsed = _parse_xml_response(resp.text)
                if parsed:
                    return parsed
                logger.warning("Could not parse XML response from %s", url)

            logger.warning(
                "Attempt %d/%d: unrecognised response (status=%d, ct=%s)",
                attempt, retries, resp.status_code, content_type,
            )

        except requests.exceptions.HTTPError as exc:
            status = exc.response.status_code if exc.response else "?"
            logger.warning("HTTP %s on attempt %d/%d: %s", status, attempt, retries, url)
            if status in (400, 401, 403):  # 재시도 불필요
                logger.error("Non-retryable HTTP %s. Check API key or URL.", status)
                return None

        except requests.exceptions.ConnectionError as exc:
            logger.warning("Connection error attempt %d/%d: %s", attempt, retries, exc)
        except requests.exceptions.Timeout:
            logger.warning("Timeout attempt %d/%d: %s", attempt, retries, url)
        except requests.exceptions.RequestException as exc:
            logger.warning("Request error attempt %d/%d: %s", attempt, retries, exc)

        if attempt < retries:
            delay = RETRY_BACKOFF_BASE ** (attempt - 1)
            logger.info("  Retrying in %.1f s …", delay)
            time.sleep(delay)

    if retries > 1:
        logger.error("All %d attempts failed for %s", retries, url)
    return None


# ─── 페이지네이션 공통 생성기 ─────────────────────────────────────────────────

def fetch_all_pages(
    base_url: str,
    operation: str,
    params: dict,
    page_size: int = PAGE_SIZE,
    max_retries: Optional[int] = None,
) -> Generator[dict, None, None]:
    """
    지정된 API 오퍼레이션의 모든 페이지를 순회하며 각 item을 yield합니다.

    Parameters
    ----------
    base_url    : 서비스 기본 URL (BID_NOTICE_BASE_URL 또는 BID_RESULT_BASE_URL)
    operation   : 오퍼레이션 영문명
    params      : 쿼리 파라미터 (ServiceKey, type 제외)
    page_size   : 페이지당 건수 (기본 PAGE_SIZE)
    max_retries : 요청당 최대 재시도 횟수 (None이면 MAX_RETRIES 사용).
                  공고번호별 단건 조회는 1 을 전달하면 빠르게 포기합니다.
    """
    url      = f"{base_url}/{operation}"
    page     = 1
    total    = None
    fetched  = 0

    while True:
        req_params = {**params, "numOfRows": page_size, "pageNo": page}

        # API rate limit 준수
        time.sleep(RATE_LIMIT_DELAY)

        data = _request_with_retry(url, req_params, max_retries=max_retries)
        if data is None:
            logger.error("[%s] Null response at page %d. Aborting.", operation, page)
            break

        body = _extract_body(data)
        if body is None:
            logger.warning("[%s] Empty/error body at page %d.", operation, page)
            break

        # 첫 페이지에서 totalCount 확인
        if total is None:
            try:
                total = int(body.get("totalCount", 0) or 0)
            except (TypeError, ValueError):
                total = 0
            logger.info("[%s] totalCount=%d", operation, total)
            if total == 0:
                logger.info("[%s] No data found.", operation)
                break

        items = _extract_items(body)
        if not items:
            logger.debug("[%s] Empty items at page %d.", operation, page)
            break

        for item in items:
            yield item
            fetched += 1

        logger.debug("[%s] page=%d  fetched=%d/%d", operation, page, fetched, total)

        if fetched >= total:
            break

        page += 1


# ─── 도메인별 편의 함수 ───────────────────────────────────────────────────────

def fetch_openg_result_list(bgn_dt: str, end_dt: str) -> Generator[dict, None, None]:
    """
    개찰결과 공사 목록 조회 (inqryDiv=3: 개찰일시 기준)
    bgn_dt, end_dt: "YYYYMMDDHHMM"
    반환 주요 필드: bidNtceNo, bidNtceOrd, bidNtceNm, opengDt,
                   prtcptCnum, opengCorpInfo, progrsDivCdNm, ntceInsttNm
    """
    params = {"inqryDiv": "3", "inqryBgnDt": bgn_dt, "inqryEndDt": end_dt}
    yield from fetch_all_pages(BID_RESULT_BASE_URL, OP_OPENG_CNSTWK, params)


def fetch_reserve_price_detail_by_date(
    bgn_dt: str, end_dt: str
) -> Generator[dict, None, None]:
    """
    개찰결과 공사 예비가격상세 목록 조회 (inqryDiv=1: 입력일시 기준)
    bgn_dt, end_dt: "YYYYMMDDHHMM"
    반환 주요 필드: bidNtceNo, bidNtceOrd, plnprc(예정가격), bssamt(기초금액),
                   compnoRsrvtnPrceSno(순번), bsisPlnprc(기초예정가격),
                   drwtYn(추첨여부), drwtNum(추첨횟수), rlOpengDt
    """
    params = {"inqryDiv": "1", "inqryBgnDt": bgn_dt, "inqryEndDt": end_dt}
    yield from fetch_all_pages(BID_RESULT_BASE_URL, OP_PREPAR_CNSTWK, params)


def fetch_reserve_price_detail_by_notice(
    notice_no: str,
) -> Generator[dict, None, None]:
    """
    예비가격상세 – 공고번호 지정 (inqryDiv=2)
    특정 공고의 예비가격 상세를 조회할 때 사용합니다.

    ★ max_retries=1: 예비가격이 없는 공고(복수예가 미적용, 데이터 부재 등)는
      API가 즉시 오류/빈 응답을 반환하므로 재시도 없이 건너뜁니다.
      날짜범위 조회(fetch_reserve_price_detail_by_date)는 MAX_RETRIES 유지.
    """
    params = {"inqryDiv": "2", "bidNtceNo": notice_no}
    yield from fetch_all_pages(
        BID_RESULT_BASE_URL, OP_PREPAR_CNSTWK, params, max_retries=1
    )


def fetch_award_list(bgn_dt: str, end_dt: str) -> Generator[dict, None, None]:
    """
    낙찰된 목록 현황 공사 조회 (inqryDiv=3: 개찰일시 기준)
    bgn_dt, end_dt: "YYYYMMDDHHMM"
    반환 주요 필드: bidNtceNo, bidNtceOrd, bidNtceNm, prtcptCnum,
                   bidwinnrNm, sucsfbidAmt, sucsfbidRate, rlOpengDt, dminsttNm
    """
    params = {"inqryDiv": "3", "inqryBgnDt": bgn_dt, "inqryEndDt": end_dt}
    yield from fetch_all_pages(BID_RESULT_BASE_URL, OP_AWARD_CNSTWK, params)


def fetch_bid_notice_list(
    bgn_dt: str, end_dt: str, page_size: int = PAGE_SIZE
) -> Generator[dict, None, None]:
    """
    입찰공고 공사 목록 조회 (inqryDiv=1: 등록일시 기준)
    지역명(cnstrtsiteRgnNm), 주공종명(mainCnsttyNm), 낙찰하한율(sucsfbidLwltRate)
    enrichment 목적으로 사용합니다.

    page_size: 페이지당 건수. 실시간 크롤링 시 999 를 권장 (API 호출 횟수 1/10 감소).
    """
    params = {"inqryDiv": "1", "inqryBgnDt": bgn_dt, "inqryEndDt": end_dt}
    yield from fetch_all_pages(BID_NOTICE_BASE_URL, OP_BID_CNSTWK, params,
                               page_size=page_size)


def fetch_bid_notice_by_no(notice_no: str, max_retries: int = 1) -> list[dict]:
    """
    입찰공고 공사 단건 조회 (inqryDiv=2: 공고번호 기준)
    max_retries=1: 데이터 없는 공고는 즉시 스킵 (기본값)
    """
    params = {"inqryDiv": "2", "bidNtceNo": notice_no}
    return list(fetch_all_pages(BID_NOTICE_BASE_URL, OP_BID_CNSTWK, params,
                                max_retries=max_retries))
