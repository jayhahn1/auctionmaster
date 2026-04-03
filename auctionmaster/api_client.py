"""HTTP client helpers for the G2B construction-bid OpenAPI.

This module wraps the bid notice and bid result endpoints with:

- retry and exponential backoff
- JSON-first parsing with XML fallback
- response-envelope normalization
- pagination over `totalCount`
- lightweight rate limiting

The public helpers yield raw API items so downstream modules can normalize them
for SQLite storage and model training.
"""

from __future__ import annotations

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


def _xml_to_dict(element: ET.Element) -> Any:
    """Convert an XML element into nested Python dict/list/str values."""
    children = list(element)
    if not children:
        return element.text or ""

    tags = [child.tag for child in children]
    if len(tags) != len(set(tags)):
        result: dict[str, Any] = {}
        for child in children:
            key = child.tag
            value = _xml_to_dict(child)
            if key in result:
                if not isinstance(result[key], list):
                    result[key] = [result[key]]
                result[key].append(value)
            else:
                result[key] = value
        return result

    return {child.tag: _xml_to_dict(child) for child in children}


def _parse_xml_response(text: str) -> Optional[dict]:
    """Parse an XML response body into a dict, logging parse failures."""
    try:
        root = ET.fromstring(text)
        return _xml_to_dict(root)
    except ET.ParseError as exc:
        logger.error("XML parse error: %s | text[:200]=%s", exc, text[:200])
        return None


def _extract_body(data: dict) -> Optional[dict]:
    """Return the API body object after unwrapping the standard envelope.

    The API usually responds with:

    `{"response": {"header": {...}, "body": {...}}}`

    Some XML-to-dict conversions may already be at the `header/body` level, so
    this helper tolerates both forms.
    """
    if "response" in data:
        data = data["response"]

    header = data.get("header", {})
    code = str(header.get("resultCode", "")).strip()
    message = header.get("resultMsg", "")

    if code not in ("00", "0"):
        logger.warning("API resultCode=%s resultMsg=%s", code, message)
        # These codes commonly mean rate limiting, transient server issues, or
        # empty/error responses where downstream pagination should stop.
        if code in ("30", "99", "12"):
            return None

    return data.get("body", {})


def _extract_items(body: dict) -> list[dict]:
    """Normalize the `items` node into a list of item dictionaries.

    The G2B API appears in two common shapes:

    - JSON style: `body["items"] = [{...}, {...}]`
    - XML style: `body["items"] = {"item": [{...}, {...}]}`
    """
    if not body:
        return []

    items_node = body.get("items")
    if not items_node:
        return []

    if isinstance(items_node, list):
        return [item for item in items_node if isinstance(item, dict)]

    if isinstance(items_node, dict):
        raw = items_node.get("item", [])
        if isinstance(raw, dict):
            return [raw]
        if isinstance(raw, list):
            return [item for item in raw if isinstance(item, dict)]

    return []


def _request_with_retry(
    url: str,
    params: dict,
    max_retries: Optional[int] = None,
) -> Optional[dict]:
    """Perform a GET request with retry, JSON parsing, and XML fallback."""
    retries = MAX_RETRIES if max_retries is None else max_retries
    full_params = {**params, "ServiceKey": require_api_key(), "type": "json"}

    for attempt in range(1, retries + 1):
        try:
            response = requests.get(url, params=full_params, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "").lower()

            try:
                return response.json()
            except (json.JSONDecodeError, ValueError):
                pass

            if "xml" in content_type or response.text.lstrip().startswith("<"):
                logger.debug("Falling back to XML parser for %s", url)
                parsed = _parse_xml_response(response.text)
                if parsed:
                    return parsed
                logger.warning("Could not parse XML response from %s", url)

            logger.warning(
                "Attempt %d/%d: unrecognised response (status=%d, ct=%s)",
                attempt,
                retries,
                response.status_code,
                content_type,
            )

        except requests.exceptions.HTTPError as exc:
            status = exc.response.status_code if exc.response else "?"
            logger.warning("HTTP %s on attempt %d/%d: %s", status, attempt, retries, url)
            if status in (400, 401, 403):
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
            logger.info("Retrying in %.1f s", delay)
            time.sleep(delay)

    if retries > 1:
        logger.error("All %d attempts failed for %s", retries, url)
    return None


def fetch_all_pages(
    base_url: str,
    operation: str,
    params: dict,
    page_size: int = PAGE_SIZE,
    max_retries: Optional[int] = None,
) -> Generator[dict, None, None]:
    """Yield every item across all API pages for one operation."""
    url = f"{base_url}/{operation}"
    page = 1
    total: Optional[int] = None
    fetched = 0

    while True:
        request_params = {**params, "numOfRows": page_size, "pageNo": page}

        time.sleep(RATE_LIMIT_DELAY)
        data = _request_with_retry(url, request_params, max_retries=max_retries)
        if data is None:
            logger.error("[%s] Null response at page %d. Aborting.", operation, page)
            break

        body = _extract_body(data)
        if body is None:
            logger.warning("[%s] Empty/error body at page %d.", operation, page)
            break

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

        logger.debug("[%s] page=%d fetched=%d/%d", operation, page, fetched, total)

        if fetched >= total:
            break

        page += 1


def fetch_openg_result_list(bgn_dt: str, end_dt: str) -> Generator[dict, None, None]:
    """Fetch opening-result rows for the provided datetime window.

    Parameters use the API format `YYYYMMDDHHMM`.
    """
    params = {"inqryDiv": "3", "inqryBgnDt": bgn_dt, "inqryEndDt": end_dt}
    yield from fetch_all_pages(BID_RESULT_BASE_URL, OP_OPENG_CNSTWK, params)


def fetch_reserve_price_detail_by_date(
    bgn_dt: str,
    end_dt: str,
) -> Generator[dict, None, None]:
    """Fetch reserve-price detail rows for the provided datetime window."""
    params = {"inqryDiv": "1", "inqryBgnDt": bgn_dt, "inqryEndDt": end_dt}
    yield from fetch_all_pages(BID_RESULT_BASE_URL, OP_PREPAR_CNSTWK, params)


def fetch_reserve_price_detail_by_notice(
    notice_no: str,
) -> Generator[dict, None, None]:
    """Fetch reserve-price detail rows for a single notice number.

    Notice-level reserve lookups are often sparse and can legitimately return
    no rows, so this wrapper intentionally uses `max_retries=1`.
    """
    params = {"inqryDiv": "2", "bidNtceNo": notice_no}
    yield from fetch_all_pages(
        BID_RESULT_BASE_URL,
        OP_PREPAR_CNSTWK,
        params,
        max_retries=1,
    )


def fetch_award_list(bgn_dt: str, end_dt: str) -> Generator[dict, None, None]:
    """Fetch award rows for the provided datetime window."""
    params = {"inqryDiv": "3", "inqryBgnDt": bgn_dt, "inqryEndDt": end_dt}
    yield from fetch_all_pages(BID_RESULT_BASE_URL, OP_AWARD_CNSTWK, params)


def fetch_bid_notice_list(
    bgn_dt: str,
    end_dt: str,
    page_size: int = PAGE_SIZE,
) -> Generator[dict, None, None]:
    """Fetch bid-notice rows for the provided datetime window."""
    params = {"inqryDiv": "1", "inqryBgnDt": bgn_dt, "inqryEndDt": end_dt}
    yield from fetch_all_pages(
        BID_NOTICE_BASE_URL,
        OP_BID_CNSTWK,
        params,
        page_size=page_size,
    )


def fetch_bid_notice_by_no(notice_no: str, max_retries: int = 1) -> list[dict]:
    """Fetch detailed bid-notice rows for one notice number."""
    params = {"inqryDiv": "2", "bidNtceNo": notice_no}
    return list(
        fetch_all_pages(
            BID_NOTICE_BASE_URL,
            OP_BID_CNSTWK,
            params,
            max_retries=max_retries,
        )
    )
