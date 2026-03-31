"""
api_client.py
=============
?섎씪?ν꽣 OpenAPI HTTP ?대씪?댁뼵??

?뱀쭠:
  - 吏??諛깆삤??exponential backoff) ?ъ떆??
  - JSON ?묐떟 ?뚯떛 (type=json ?뚮씪誘명꽣 ?ъ슜)
  - XML ?묐떟 ?대갚 ?뚯떛
  - ?섏씠吏?ㅼ씠???먮룞 泥섎━ (totalCount 湲곕컲)
  - 30 tps 珥덇낵 諛⑹?瑜??꾪븳 ?붿껌 媛꾧꺽 ?쒖뼱
  - ?묐떟 resultCode 寃??諛?寃쎄퀬

API ?묐떟 援ъ“ (JSON):
  {
    "response": {
      "header": {"resultCode": "00", "resultMsg": "?뺤긽"},
      "body": {
        "items": {"item": [{...}, ...]},   ??蹂듭닔 嫄?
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

from auctionmaster.config import (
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
    require_api_key,
)

logger = logging.getLogger(__name__)


# ??? ?묐떟 ?뚯떛 ?ы띁 ???????????????????????????????????????????????????????????

def _xml_to_dict(element: ET.Element) -> Any:
    """ElementTree Element瑜?dict/list/str濡?蹂?섑빀?덈떎."""
    children = list(element)
    if not children:
        return element.text or ""
    # ?숈씪 ?쒓렇 ?대쫫???щ윭 媛쒕㈃ list濡?
    tags = [c.tag for c in children]
    if len(tags) != len(set(tags)):
        # 以묐났 ?쒓렇 ??list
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
    """XML ?묐떟 ?띿뒪?몃? dict濡?蹂?섑빀?덈떎."""
    try:
        root = ET.fromstring(text)
        return _xml_to_dict(root)
    except ET.ParseError as exc:
        logger.error("XML parse error: %s | text[:200]=%s", exc, text[:200])
        return None


def _extract_body(data: dict) -> Optional[dict]:
    """
    JSON ?묐떟 遊됲닾(envelope)?먯꽌 body瑜?爰쇰깄?덈떎.
    吏???뺤떇:
      {"response": {"header": ..., "body": ...}}
      {"header": ..., "body": ...}           ???쇰? ?붾뱶?ъ씤??
    """
    if "response" in data:
        data = data["response"]
    header = data.get("header", {})
    code   = str(header.get("resultCode", "")).strip()
    msg    = header.get("resultMsg", "")

    if code not in ("00", "0"):
        logger.warning("API resultCode=%s resultMsg=%s", code, msg)
        # 30 = ?쒕퉬???ㅻ쪟, 99 = ?쇱떆 以묒? ???ъ떆????곸쑝濡?None 諛섑솚
        if code in ("30", "99", "12"):
            return None

    return data.get("body", {})


def _extract_items(body: dict) -> list[dict]:
    """
    body.items 瑜?list[dict] 濡??뺢퇋?뷀빀?덈떎.

    API ?묐떟 援ъ“??踰꾩쟾/?붾뱶?ъ씤?몄뿉 ?곕씪 ??媛吏 ?뺥깭媛 議댁옱?⑸땲??
      ?뺥깭 A (?꾩옱 JSON):  body["items"] = [{...}, ...]          ??吏곸젒 list
      ?뺥깭 B (XML 蹂??:   body["items"] = {"item": [{...},...]} ??以묒꺽 dict
    ?묒そ??紐⑤몢 泥섎━?⑸땲??
    """
    if not body:
        return []
    items_node = body.get("items")
    if not items_node:
        return []

    # ?뺥깭 A: items媛 ?대? list
    if isinstance(items_node, list):
        return [i for i in items_node if isinstance(i, dict)]

    # ?뺥깭 B: items媛 dict ??.item ???묎렐
    if isinstance(items_node, dict):
        raw = items_node.get("item", [])
        if isinstance(raw, dict):
            return [raw]
        if isinstance(raw, list):
            return [i for i in raw if isinstance(i, dict)]

    return []


# ??? ?듭떖 HTTP ?붿껌 ???????????????????????????????????????????????????????????

def _request_with_retry(
    url: str,
    params: dict,
    max_retries: Optional[int] = None,
) -> Optional[dict]:
    """
    吏??諛깆삤???ъ떆?꾨? ?ы븿??GET ?붿껌.
    ?깃났 ???뚯떛??dict, ?ㅽ뙣 ??None??諛섑솚?⑸땲??

    Parameters
    ----------
    max_retries : ?ъ떆???잛닔 ?곹븳 (None?대㈃ config.MAX_RETRIES ?ъ슜).
                  怨듦퀬踰덊샇蹂??④굔 議고쉶泥섎읆 ?곗씠??誘몄〈?ш? ?뺤긽??寃쎌슦 1???꾨떖?섎㈃
                  ?ㅽ뙣 利됱떆 ?ш린?섏뿬 ?湲??쒓컙 ??퉬瑜?諛⑹??⑸땲??
    """
    retries = MAX_RETRIES if max_retries is None else max_retries

    # ServiceKey? type? ??긽 ?ы븿
    full_params = {**params, "ServiceKey": require_api_key(), "type": "json"}

    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(url, params=full_params, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()

            content_type = resp.headers.get("Content-Type", "").lower()

            # ?? JSON ?뚯떛 ?쒕룄 ???????????????????????????????????????????????
            try:
                data = resp.json()
                return data
            except (json.JSONDecodeError, ValueError):
                pass

            # ?? XML ?대갚 ?????????????????????????????????????????????????????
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
            if status in (400, 401, 403):  # ?ъ떆??遺덊븘??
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
            logger.info("  Retrying in %.1f s", delay)
            time.sleep(delay)

    if retries > 1:
        logger.error("All %d attempts failed for %s", retries, url)
    return None


# ??? ?섏씠吏?ㅼ씠??怨듯넻 ?앹꽦湲??????????????????????????????????????????????????

def fetch_all_pages(
    base_url: str,
    operation: str,
    params: dict,
    page_size: int = PAGE_SIZE,
    max_retries: Optional[int] = None,
) -> Generator[dict, None, None]:
    """
    吏?뺣맂 API ?ㅽ띁?덉씠?섏쓽 紐⑤뱺 ?섏씠吏瑜??쒗쉶?섎ŉ 媛?item??yield?⑸땲??

    Parameters
    ----------
    base_url    : ?쒕퉬??湲곕낯 URL (BID_NOTICE_BASE_URL ?먮뒗 BID_RESULT_BASE_URL)
    operation   : ?ㅽ띁?덉씠???곷Ц紐?
    params      : 荑쇰━ ?뚮씪誘명꽣 (ServiceKey, type ?쒖쇅)
    page_size   : ?섏씠吏??嫄댁닔 (湲곕낯 PAGE_SIZE)
    max_retries : ?붿껌??理쒕? ?ъ떆???잛닔 (None?대㈃ MAX_RETRIES ?ъ슜).
                  怨듦퀬踰덊샇蹂??④굔 議고쉶??1 ???꾨떖?섎㈃ 鍮좊Ⅴ寃??ш린?⑸땲??
    """
    url      = f"{base_url}/{operation}"
    page     = 1
    total    = None
    fetched  = 0

    while True:
        req_params = {**params, "numOfRows": page_size, "pageNo": page}

        # API rate limit 以??
        time.sleep(RATE_LIMIT_DELAY)

        data = _request_with_retry(url, req_params, max_retries=max_retries)
        if data is None:
            logger.error("[%s] Null response at page %d. Aborting.", operation, page)
            break

        body = _extract_body(data)
        if body is None:
            logger.warning("[%s] Empty/error body at page %d.", operation, page)
            break

        # 泥??섏씠吏?먯꽌 totalCount ?뺤씤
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


# ??? ?꾨찓?몃퀎 ?몄쓽 ?⑥닔 ???????????????????????????????????????????????????????

def fetch_openg_result_list(bgn_dt: str, end_dt: str) -> Generator[dict, None, None]:
    """
    媛쒖같寃곌낵 怨듭궗 紐⑸줉 議고쉶 (inqryDiv=3: 媛쒖같?쇱떆 湲곗?)
    bgn_dt, end_dt: "YYYYMMDDHHMM"
    諛섑솚 二쇱슂 ?꾨뱶: bidNtceNo, bidNtceOrd, bidNtceNm, opengDt,
                   prtcptCnum, opengCorpInfo, progrsDivCdNm, ntceInsttNm
    """
    params = {"inqryDiv": "3", "inqryBgnDt": bgn_dt, "inqryEndDt": end_dt}
    yield from fetch_all_pages(BID_RESULT_BASE_URL, OP_OPENG_CNSTWK, params)


def fetch_reserve_price_detail_by_date(
    bgn_dt: str, end_dt: str
) -> Generator[dict, None, None]:
    """
    媛쒖같寃곌낵 怨듭궗 ?덈퉬媛寃⑹긽??紐⑸줉 議고쉶 (inqryDiv=1: ?낅젰?쇱떆 湲곗?)
    bgn_dt, end_dt: "YYYYMMDDHHMM"
    諛섑솚 二쇱슂 ?꾨뱶: bidNtceNo, bidNtceOrd, plnprc(?덉젙媛寃?, bssamt(湲곗큹湲덉븸),
                   compnoRsrvtnPrceSno(?쒕쾲), bsisPlnprc(湲곗큹?덉젙媛寃?,
                   drwtYn(異붿꺼?щ?), drwtNum(異붿꺼?잛닔), rlOpengDt
    """
    params = {"inqryDiv": "1", "inqryBgnDt": bgn_dt, "inqryEndDt": end_dt}
    yield from fetch_all_pages(BID_RESULT_BASE_URL, OP_PREPAR_CNSTWK, params)


def fetch_reserve_price_detail_by_notice(
    notice_no: str,
) -> Generator[dict, None, None]:
    """
    ?덈퉬媛寃⑹긽????怨듦퀬踰덊샇 吏??(inqryDiv=2)
    ?뱀젙 怨듦퀬???덈퉬媛寃??곸꽭瑜?議고쉶?????ъ슜?⑸땲??

    ??max_retries=1: ?덈퉬媛寃⑹씠 ?녿뒗 怨듦퀬(蹂듭닔?덇? 誘몄쟻?? ?곗씠??遺??????
      API媛 利됱떆 ?ㅻ쪟/鍮??묐떟??諛섑솚?섎?濡??ъ떆???놁씠 嫄대꼫?곷땲??
      ?좎쭨踰붿쐞 議고쉶(fetch_reserve_price_detail_by_date)??MAX_RETRIES ?좎?.
    """
    params = {"inqryDiv": "2", "bidNtceNo": notice_no}
    yield from fetch_all_pages(
        BID_RESULT_BASE_URL, OP_PREPAR_CNSTWK, params, max_retries=1
    )


def fetch_award_list(bgn_dt: str, end_dt: str) -> Generator[dict, None, None]:
    """
    ?숈같??紐⑸줉 ?꾪솴 怨듭궗 議고쉶 (inqryDiv=3: 媛쒖같?쇱떆 湲곗?)
    bgn_dt, end_dt: "YYYYMMDDHHMM"
    諛섑솚 二쇱슂 ?꾨뱶: bidNtceNo, bidNtceOrd, bidNtceNm, prtcptCnum,
                   bidwinnrNm, sucsfbidAmt, sucsfbidRate, rlOpengDt, dminsttNm
    """
    params = {"inqryDiv": "3", "inqryBgnDt": bgn_dt, "inqryEndDt": end_dt}
    yield from fetch_all_pages(BID_RESULT_BASE_URL, OP_AWARD_CNSTWK, params)


def fetch_bid_notice_list(
    bgn_dt: str, end_dt: str, page_size: int = PAGE_SIZE
) -> Generator[dict, None, None]:
    """
    ?낆같怨듦퀬 怨듭궗 紐⑸줉 議고쉶 (inqryDiv=1: ?깅줉?쇱떆 湲곗?)
    吏??챸(cnstrtsiteRgnNm), 二쇨났醫낅챸(mainCnsttyNm), ?숈같?섑븳??sucsfbidLwltRate)
    enrichment 紐⑹쟻?쇰줈 ?ъ슜?⑸땲??

    page_size: ?섏씠吏??嫄댁닔. ?ㅼ떆媛??щ·留???999 瑜?沅뚯옣 (API ?몄텧 ?잛닔 1/10 媛먯냼).
    """
    params = {"inqryDiv": "1", "inqryBgnDt": bgn_dt, "inqryEndDt": end_dt}
    yield from fetch_all_pages(BID_NOTICE_BASE_URL, OP_BID_CNSTWK, params,
                               page_size=page_size)


def fetch_bid_notice_by_no(notice_no: str, max_retries: int = 1) -> list[dict]:
    """
    ?낆같怨듦퀬 怨듭궗 ?④굔 議고쉶 (inqryDiv=2: 怨듦퀬踰덊샇 湲곗?)
    max_retries=1: ?곗씠???녿뒗 怨듦퀬??利됱떆 ?ㅽ궢 (湲곕낯媛?
    """
    params = {"inqryDiv": "2", "bidNtceNo": notice_no}
    return list(fetch_all_pages(BID_NOTICE_BASE_URL, OP_BID_CNSTWK, params,
                                max_retries=max_retries))

