import unittest

import pandas as pd

from .instrument_sample_audit import audit


class InstrumentSampleAuditTest(unittest.TestCase):
    def test_reports_title_evidence_without_verifying_continuity(self):
        timeline = pd.DataFrame([{
            "old_code": "000022", "new_code": "001872", "new_code_start": "20181226", "market": "SZ"
        }])
        announcements = pd.DataFrame([
            {"stock_code": "000022.SZ", "announcement_time": "2018-12-26 00:00:00",
             "announcement_title": "关于变更证券简称和证券代码实施的公告", "url_hash": "a"},
            {"stock_code": "000022.SZ", "announcement_time": "2019-03-01 00:00:00",
             "announcement_title": "其他公告", "url_hash": "b"},
        ])
        row = audit(timeline, announcements, window=90, pairs=(("000022", "001872"),)).iloc[0]
        self.assertEqual(row.strong_rows, 1)
        self.assertEqual(row.economic_continuity, "unverified")


if __name__ == "__main__":
    unittest.main()
