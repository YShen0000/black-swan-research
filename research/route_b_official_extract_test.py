import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from .route_b_official_extract import _dates, document_dates, extract_record


class RouteBOfficialExtractTest(unittest.TestCase):
    def test_halt_interval_is_not_the_restart_or_previous_close(self):
        text = ('停复牌安排：2022年2月21日起至2022年2月24日公司股票停牌4个交易日，'
                '并于2022年2月25日开市起复牌。除权除息日前股票收盘价为2022年2月18日收盘价。'
                '转增股本上市日：2022年2月25日。股权登记日为2022年2月30日。')
        self.assertEqual(document_dates(text), {'suspension_date': ['2022-02-21'],
                                                'resumption_date': ['2022-02-25'],
                                                'listing_date': ['2022-02-25']})

    def test_shared_listing_date_and_separate_halt(self):
        text = ('除权除息日及上市 日为2021年12月31日。2021年12月30日停牌1个交易日，'
                '并于2021年12月31日复牌，停牌期间将办理登记。')
        dates = document_dates(text)
        self.assertEqual(dates['ex_rights_date'], dates['listing_date'])
        self.assertEqual(dates['suspension_date'], ['2021-12-30'])
        self.assertEqual(dates['resumption_date'], ['2021-12-31'])

    def test_dates_are_normalized_without_becoming_event_timing(self):
        self.assertEqual(_dates("公告日期：2025 年 12 月 16 日；另见 2026年1月2日"),
                         ["2025-12-16", "2026-01-02"])

    def test_record_contains_reviewable_fields_only(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "abc.pdf"
            path.write_bytes(b"%PDF-1.7 fixture")
            row = pd.Series({
                "ann_url": "https://static.sse.com.cn/test.pdf",
                "final_url": "https://static.sse.com.cn/test.pdf",
                "body_path": str(path),
                "body_sha256": "unused in extraction",
            })
            text = ("证券代码：600518 关于重整计划资本公积金转增股本事项实施的公告 "
                    "2025年12月16日 股权登记日：2025年12月30日，转增股票上市日为2025年12月31日 "
                    "每10股转增13股，不向原股东分配")
            with patch("research.route_b_official_extract.extract_text", return_value=(text, 1)):
                result = extract_record(row, Path(folder))
            self.assertEqual(result["security_codes"], ["600518"])
            self.assertIn("restructuring", result["keyword_hits"])
            self.assertIn("capital_reserve_conversion", result["keyword_hits"])
            self.assertEqual(result["mentioned_dates"], ["2025-12-16", "2025-12-30", "2025-12-31"])
            self.assertEqual(result["document_event_dates"], {
                "registration_date": ["2025-12-30"],
                "listing_date": ["2025-12-31"],
            })
            self.assertIn("不向原股东分配", result["document_rights_snippets"])
            self.assertTrue(result["manual_review_required"])
            self.assertIsNone(result["available_at"])


if __name__ == "__main__":
    unittest.main()
