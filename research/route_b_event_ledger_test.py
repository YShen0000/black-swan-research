import tempfile
import unittest
from pathlib import Path

import pandas as pd

from .route_b_event_ledger import _code_changes, _rows


class RouteBEventLedgerTest(unittest.TestCase):
    def test_date_only_events_never_get_available_at(self):
        frame = pd.DataFrame([{
            "stock_code": "600000.SH", "announcement_time": "2020-01-02 00:00:00",
            "stock_name": "test", "announcement_title": "公告", "url_hash": "x",
        }])
        rows = _rows(frame, "ANNOUNCEMENT", {"600000.SH"}, "announcement_time",
                     symbol_column="stock_code", published_column="announcement_time")
        self.assertTrue(rows.available_at.isna().all())
        self.assertEqual(rows.iloc[0].availability_status, "unproven")

    def test_code_changes_keep_old_and_new_separate(self):
        frame = pd.DataFrame([{
            "old_code": "600000", "new_code": "600001", "new_code_start": "20200102", "market": "SH",
        }])
        rows = _code_changes(frame, {"600000.SH", "600001.SH"})
        self.assertEqual(set(rows.symbol), {"600000.SH", "600001.SH"})
        self.assertTrue(rows.available_at.isna().all())
        self.assertTrue(rows.economic_continuity.eq("unverified").all())


if __name__ == "__main__":
    unittest.main()
