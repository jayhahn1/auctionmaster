"""Smoke tests for ingest normalization and SQLite helpers."""

from __future__ import annotations

import shutil
import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path

from auctionmaster.db import (
    db_session,
    fetch_training_data,
    get_db_stats,
    init_db,
    upsert_reserve_price,
    upsert_tender,
)
from auctionmaster.ingest import (
    _matches_region_filter,
    normalise_bid_notice_item,
    normalise_openg_item,
    normalise_prepar_item,
)


TEST_TEMP_ROOT = Path(__file__).resolve().parents[1] / ".tmp_test"


@contextmanager
def sandbox_workdir():
    TEST_TEMP_ROOT.mkdir(exist_ok=True)
    path = TEST_TEMP_ROOT / f"run_{uuid.uuid4().hex}"
    path.mkdir(parents=True, exist_ok=False)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


class IngestNormalisationSmokeTests(unittest.TestCase):
    def test_normalise_openg_item_extracts_provisional_win_bid(self) -> None:
        item = {
            "bidNtceNo": "TEST-OPEN-001",
            "bidNtceOrd": "000",
            "bidNtceNm": "Sample opening result",
            "ntceInsttNm": "경기도 광주시",
            "opengDt": "2026-03-31 10:00:00",
            "prtcptCnum": "15",
            "opengCorpInfo": "123^Sample Corp^1111111111^987654321",
            "progrsDivCdNm": "개찰",
        }

        record = normalise_openg_item(item)
        self.assertEqual(record["notice_no"], "TEST-OPEN-001")
        self.assertEqual(record["region"], "경기")
        self.assertEqual(record["win_bid"], 987654321.0)
        self.assertEqual(record["bidders_count"], 15)

    def test_normalise_bid_notice_item_uses_region_fallback(self) -> None:
        item = {
            "bidNtceNo": "TEST-NOTICE-001",
            "bidNtceOrd": "000",
            "bidNtceNm": "Fallback region notice",
            "ntceInsttNm": "경기도 광주시",
            "mainCnsttyNm": "조경식재시설물공사",
            "bssamt": "350000000",
            "opengDt": "2026-03-31 11:00:00",
            "sucsfbidLwltRate": "89.745",
        }

        record = normalise_bid_notice_item(item)
        self.assertEqual(record["region"], "경기")
        self.assertEqual(record["lower_rate"], 89.745)
        self.assertEqual(record["base_amount"], 350000000.0)

    def test_normalise_prepar_item_emits_tender_and_reserve_rows(self) -> None:
        item = {
            "bidNtceNo": "TEST-PREPAR-001",
            "bidNtceOrd": "000",
            "bidNtceNm": "Reserve detail notice",
            "ntceInsttNm": "경기도 광주시",
            "bssamt": "350000000",
            "rlOpengDt": "2026-03-31 11:00:00",
            "plnprc": "340000000",
            "bidClsfcNo": "0",
            "rbidNo": "000",
            "compnoRsrvtnPrceSno": "1",
            "bsisPlnprc": "341000000",
            "drwtYn": "Y",
            "drwtNum": "2",
        }

        tender_partial, reserve_record = normalise_prepar_item(item)
        self.assertEqual(tender_partial["region"], "경기")
        self.assertEqual(tender_partial["est_price"], 340000000.0)
        self.assertEqual(reserve_record["seq_no"], 1)
        self.assertEqual(reserve_record["reserve_price"], 341000000.0)
        self.assertEqual(reserve_record["is_drawn"], 1)

    def test_region_filter_matches_region_and_org_name(self) -> None:
        by_region = {"region": "경기", "org_name": "광주시"}
        by_org_name = {"region": None, "org_name": "경기도 광주시"}
        self.assertTrue(_matches_region_filter(by_region, ["경기"]))
        self.assertTrue(_matches_region_filter(by_org_name, ["경기"]))
        self.assertFalse(_matches_region_filter(by_region, ["서울"]))


class DatabaseSmokeTests(unittest.TestCase):
    def test_init_db_and_fetch_training_data(self) -> None:
        with sandbox_workdir() as tmp_path:
            db_path = tmp_path / "auctionmaster.db"
            init_db(str(db_path))

            with db_session(str(db_path)) as conn:
                upsert_tender(
                    conn,
                    {
                        "notice_no": "TEST-DB-001",
                        "notice_ord": "000",
                        "notice_name": "DB smoke notice",
                        "org_name": "경기도 광주시",
                        "region": "경기",
                        "work_type": "조경식재시설물공사",
                        "base_amount": 100000000,
                        "open_datetime": "2026-03-31 09:00:00",
                        "est_price": 95000000,
                        "win_bid": 91000000,
                        "bidders_count": 12,
                        "lower_rate": 89.745,
                    },
                )
                upsert_reserve_price(
                    conn,
                    {
                        "notice_no": "TEST-DB-001",
                        "notice_ord": "000",
                        "seq_no": 1,
                        "reserve_price": 95100000,
                    },
                )

            with db_session(str(db_path)) as conn:
                stats = get_db_stats(conn)
                rows = fetch_training_data(
                    conn,
                    filter_regions=["경기"],
                    filter_work_types=["조경식재시설물"],
                    date_start="2026-03-01",
                    date_end="2026-03-31",
                )

            self.assertEqual(stats["total_tenders"], 1)
            self.assertEqual(stats["tenders_with_est_price"], 1)
            self.assertEqual(stats["tenders_with_win_bid"], 1)
            self.assertEqual(stats["total_reserve_prices"], 1)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["notice_no"], "TEST-DB-001")


if __name__ == "__main__":
    unittest.main()
