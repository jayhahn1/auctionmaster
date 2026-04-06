"""Smoke tests for the API client helpers."""

from __future__ import annotations

import json
import unittest
from unittest.mock import Mock, patch

from auctionmaster import api_client


class ApiClientSmokeTests(unittest.TestCase):
    def test_extract_items_supports_json_and_xml_shapes(self) -> None:
        json_body = {"items": [{"notice_no": "A"}, {"notice_no": "B"}]}
        xml_body = {"items": {"item": [{"notice_no": "C"}, {"notice_no": "D"}]}}

        self.assertEqual(len(api_client._extract_items(json_body)), 2)
        self.assertEqual(len(api_client._extract_items(xml_body)), 2)

    def test_extract_body_returns_none_for_known_empty_error_codes(self) -> None:
        payload = {
            "response": {
                "header": {"resultCode": "30", "resultMsg": "temporary throttle"},
                "body": {"items": [{"notice_no": "IGNORED"}]},
            }
        }

        self.assertIsNone(api_client._extract_body(payload))

    def test_request_with_retry_falls_back_to_xml(self) -> None:
        response = Mock()
        response.headers = {"Content-Type": "application/xml"}
        response.status_code = 200
        response.text = (
            "<response><header><resultCode>00</resultCode></header>"
            "<body><items><item><notice_no>XML-001</notice_no></item></items>"
            "<totalCount>1</totalCount></body></response>"
        )
        response.raise_for_status.return_value = None
        response.json.side_effect = json.JSONDecodeError("bad json", "", 0)

        with (
            patch.object(api_client, "require_api_key", return_value="test-key"),
            patch.object(api_client.requests, "get", return_value=response),
        ):
            payload = api_client._request_with_retry(
                "https://example.test/api",
                {"inqryDiv": "1"},
                max_retries=1,
            )

        self.assertIsInstance(payload, dict)
        self.assertIn("body", payload)

    def test_fetch_all_pages_paginates_until_total_count(self) -> None:
        page_one = {
            "response": {
                "header": {"resultCode": "00", "resultMsg": "OK"},
                "body": {
                    "items": [{"notice_no": "N1"}, {"notice_no": "N2"}],
                    "totalCount": 3,
                },
            }
        }
        page_two = {
            "response": {
                "header": {"resultCode": "00", "resultMsg": "OK"},
                "body": {
                    "items": [{"notice_no": "N3"}],
                    "totalCount": 3,
                },
            }
        }

        with (
            patch.object(api_client.time, "sleep"),
            patch.object(api_client, "_request_with_retry", side_effect=[page_one, page_two]) as request_mock,
        ):
            items = list(
                api_client.fetch_all_pages(
                    "https://example.test/base",
                    "sampleOperation",
                    {"inqryDiv": "1"},
                    page_size=2,
                    max_retries=1,
                )
            )

        self.assertEqual([item["notice_no"] for item in items], ["N1", "N2", "N3"])
        self.assertEqual(request_mock.call_count, 2)
        first_url, first_params = request_mock.call_args_list[0].args[:2]
        second_url, second_params = request_mock.call_args_list[1].args[:2]
        self.assertEqual(first_url, "https://example.test/base/sampleOperation")
        self.assertEqual(second_url, "https://example.test/base/sampleOperation")
        self.assertEqual(first_params["pageNo"], 1)
        self.assertEqual(second_params["pageNo"], 2)

    def test_fetch_bid_notice_by_no_collects_list_result(self) -> None:
        items = [{"notice_no": "NOTICE-001"}]

        with patch.object(api_client, "fetch_all_pages", return_value=iter(items)) as fetch_mock:
            result = api_client.fetch_bid_notice_by_no("NOTICE-001", max_retries=1)

        self.assertEqual(result, items)
        _, kwargs = fetch_mock.call_args
        self.assertEqual(kwargs["max_retries"], 1)


if __name__ == "__main__":
    unittest.main()
