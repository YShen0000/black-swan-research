from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import pandas as pd

from . import instrument_evidence
from . import export_instrument_evidence


class InstrumentEvidenceTest(TestCase):
    def test_normalizes_code_change_without_merging_symbols(self):
        frame = pd.DataFrame([
            {
                "stock_name": "三六零",
                "old_code": "601313",
                "new_code": "601360",
                "old_code_start": "20120116",
                "old_code_end": "20180227",
                "old_last_trade_dt": "20180227",
                "new_code_start": "20180228",
                "new_first_trade_dt": "20180228",
                "market": "SH",
            }
        ])
        result = instrument_evidence.normalize_code_changes(frame)
        self.assertEqual(result.iloc[0].old_symbol, "601313.SH")
        self.assertEqual(result.iloc[0].new_symbol, "601360.SH")
        self.assertTrue(result.iloc[0].transition_day_match)
        self.assertEqual(result.iloc[0].continuity_status, "code_continuity_only")

    def test_normalizes_announcement_day_and_timestamp_precision(self):
        frame = pd.DataFrame([
            {
                "stock_code": "601313.SH",
                "announcement_time": "2017-11-03 00:00:00",
                "announcement_title": "审计报告",
                "announcement_id": "a",
                "url_hash": "h",
            },
            {
                "stock_code": "601313.SH",
                "announcement_time": "2018-03-27 19:58:46",
                "announcement_title": "晚间公告",
                "announcement_id": "b",
                "url_hash": "i",
            },
        ])
        result = instrument_evidence.normalize_announcements(frame)
        self.assertEqual(result.announcement_day.tolist(), ["20171103", "20180327"])
        self.assertEqual(result.availability_precision.tolist(), ["day", "timestamp"])

    def test_links_transition_window_announcements_without_granting_identity(self):
        changes = instrument_evidence.normalize_code_changes(pd.DataFrame([
            {
                "stock_name": "三六零", "old_code": "601313", "new_code": "601360",
                "old_code_start": "20120116", "old_code_end": "20180227",
                "old_last_trade_dt": "20180227", "new_code_start": "20180228",
                "new_first_trade_dt": "20180228", "market": "SH",
            }
        ]))
        announcements = instrument_evidence.normalize_announcements(pd.DataFrame([
            {
                "stock_code": "601313.SH", "announcement_time": "2018-02-23 00:00:00",
                "announcement_title": "资产过户公告",
            }
        ]))
        linked = instrument_evidence.link_code_changes(changes, announcements)
        self.assertEqual(linked.iloc[0].announcement_rows_near_transition, 1)
        self.assertTrue(linked.iloc[0].announcement_day_evidence)
        self.assertEqual(linked.iloc[0].continuity_status, "code_continuity_only")

    def test_missing_optional_sources_are_safe(self):
        with TemporaryDirectory() as folder:
            report, changes, announcements = instrument_evidence.audit(Path(folder))
        self.assertEqual(report["code_change_rows"], 0)
        self.assertEqual(report["announcement_rows"], 0)
        self.assertTrue(changes.empty)
        self.assertTrue(announcements.empty)

    def test_export_deduplicates_list_valued_announcement_fields(self):
        class FakeApi:
            def stk_code_change_timeline(self, raw):
                return {"data": [{"old_code": "000001", "new_code": "000002"}]}

            def market_announcements(self, **kwargs):
                return pd.DataFrame([
                    {
                        "stock_code": "601313.SH",
                        "announcement_id": "a",
                        "url_hash": "h",
                        "announcement_time": "2018-02-23 00:00:00",
                        "announcement_title": "公告",
                        "categories": ["board"],
                    },
                    {
                        "stock_code": "601313.SH",
                        "announcement_id": "a",
                        "url_hash": "h",
                        "announcement_time": "2018-02-23 00:00:00",
                        "announcement_title": "公告",
                        "categories": ["board"],
                    },
                ])

        _, announcements, manifest = export_instrument_evidence.fetch(
            FakeApi(), ["601313.SH"], "20180101", "20181231", None
        )
        self.assertEqual(len(announcements), 1)
        self.assertEqual(manifest["announcement_rows"], 1)
