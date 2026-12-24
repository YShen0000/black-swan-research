import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from .route_b_official_extract import _dates, extract_record


class RouteBOfficialExtractTest(unittest.TestCase):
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
