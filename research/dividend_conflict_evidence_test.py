import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from .dividend_conflict_evidence import _symbol, _window, report


class DividendConflictEvidenceTest(unittest.TestCase):
    def test_symbol_normalization(self):
        self.assertEqual(_symbol("738"), "000738.SZ")
        self.assertEqual(_symbol("600015.SH"), "600015.SH")

    def test_window_is_before_and_after_ex_date(self):
        start, end = _window(pd.Timestamp("2024-06-24"))
        self.assertEqual(start, "20240326")
        self.assertEqual(end, "20240724")

    def test_report_is_evidence_only(self):
        detail = pd.DataFrame([{
            "symbol": "000738.SZ", "ex_date": "2013-06-14",
            "announcement_time": "2013-06-05T00:00:00",
            "published_before_ex_date": True,
            "announcement_title": "权益分派实施公告", "url_hash": "abc",
            "evidence_status": "public_announcement_only",
        }])
        with TemporaryDirectory() as folder:
            external = Path(folder)
            (external / "dividends.parquet").write_bytes(b"fixture")
            result = report(detail, external)
        self.assertEqual(result["groups_with_matching_announcements"], 1)
        self.assertIn("evidence only", result["decision"])


if __name__ == "__main__":
    unittest.main()
