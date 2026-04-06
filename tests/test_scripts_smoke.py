"""Smoke tests for cleaned operational scripts."""

from __future__ import annotations

import unittest
from datetime import date, timedelta
from unittest.mock import Mock, patch

from scripts import api_watcher, auto_collector, base_amount_watcher, enrich_est_price, supplement_watcher


class AutoCollectorScriptTests(unittest.TestCase):
    def test_get_last_end_date_defaults_to_day_before_default_start(self) -> None:
        expected = auto_collector.DEFAULT_START - timedelta(days=1)
        self.assertEqual(auto_collector._get_last_end_date({}), expected)

    def test_parse_date_arg_supports_two_formats(self) -> None:
        self.assertEqual(auto_collector._parse_date_arg("20260403"), date(2026, 4, 3))
        self.assertEqual(auto_collector._parse_date_arg("2026-04-03"), date(2026, 4, 3))


class EnrichEstPriceScriptTests(unittest.TestCase):
    def test_parse_est_from_corp_info_reconstructs_est_price(self) -> None:
        corp_info = "Sample Corp^1111111111^Owner^297829000^87.81|ignored"
        est_price = enrich_est_price._parse_est_from_corp_info(corp_info)
        self.assertIsNotNone(est_price)
        assert est_price is not None
        self.assertAlmostEqual(est_price, 339174353.71825534, places=3)

    def test_parse_est_from_corp_info_rejects_bad_payload(self) -> None:
        self.assertIsNone(enrich_est_price._parse_est_from_corp_info("bad-payload"))


class WatcherScriptTests(unittest.TestCase):
    def test_base_amount_watcher_api_alive_uses_notice_detail(self) -> None:
        with patch("auctionmaster.api_client.fetch_bid_notice_by_no", return_value=[{"notice_no": "N1"}]):
            self.assertTrue(base_amount_watcher.is_api_alive())

    def test_api_watcher_health_check_reads_total_count(self) -> None:
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "response": {
                "body": {
                    "totalCount": 1,
                }
            }
        }

        with (
            patch("auctionmaster.config.require_api_key", return_value="test-key"),
            patch.object(api_watcher.requests, "get", return_value=response),
        ):
            self.assertTrue(api_watcher._check_api_alive())

    def test_supplement_watcher_api_alive_reads_total_count(self) -> None:
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "response": {
                "body": {
                    "totalCount": 1,
                }
            }
        }

        with (
            patch("auctionmaster.config.require_api_key", return_value="test-key"),
            patch("requests.get", return_value=response),
        ):
            self.assertTrue(supplement_watcher._api_alive())


if __name__ == "__main__":
    unittest.main()
