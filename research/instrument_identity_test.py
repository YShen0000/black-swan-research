from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import pandas as pd

from . import instrument_identity


class InstrumentIdentityTest(TestCase):
    def test_builds_code_level_facts_without_merging_symbols(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pd.DataFrame([
                {"symbol": "000001", "exchange": "SZ", "date": "2001-01-01", "status": "上市",
                 "name": "A", "change_details": ""},
                {"symbol": "000001", "exchange": "SZ", "date": "2020-01-01", "status": "终止上市",
                 "name": "A", "change_details": ""},
            ]).to_parquet(root / "status_change.parquet")
            pd.DataFrame([
                {"symbol": "000001", "exchange": "SZ", "name": "A", "start_date": "2001-01-01", "end_date": None},
            ]).to_parquet(root / "names.parquet")
            pd.DataFrame([
                {"symbol": "000001", "exchange": "SZ", "type": "ST", "name": "ST A",
                 "date": "2010-01-01", "st_start_date": "2010-01-01", "st_end_date": "2011-01-01"},
            ]).to_parquet(root / "risk_warning.parquet")
            pd.DataFrame([
                {"symbol": "000001", "exchange": "SZ", "date": "2012-01-01", "suspension_type": "full-day",
                 "suspend_time": None, "resume_time": "2012-01-02", "reason": "test"},
            ]).to_parquet(root / "suspension.parquet")
            report, events, intervals, conflicts = instrument_identity.audit(root)

        self.assertEqual(report["canonical_mapping_rows"], 0)
        self.assertEqual(report["conflict_rows"], 1)
        self.assertEqual(set(report["supplementary_sources"]), {"rights_issue", "share_change"})
        self.assertTrue(all(not item["exists"] for item in report["supplementary_sources"].values()))
        self.assertEqual(set(events["event_type"]), {"STATUS_CHANGE", "NAME_CHANGE", "RISK_WARNING", "SUSPEND", "RESUME"})
        self.assertEqual(intervals.iloc[0]["instrument_id"], "code:000001.SZ")
        self.assertEqual(intervals.iloc[0]["identity_status"], "code_level_only")
        self.assertTrue(conflicts.iloc[0]["do_not_merge"])

    def test_does_not_turn_intraday_resume_clock_into_a_date(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            base = {"symbol": "000001", "exchange": "SZ"}
            pd.DataFrame([{**base, "date": "2020-01-01", "status": "上市",
                           "name": "A", "change_details": ""}]).to_parquet(root / "status_change.parquet")
            pd.DataFrame([{**base, "name": "A", "start_date": "2020-01-01", "end_date": None}]).to_parquet(
                root / "names.parquet")
            pd.DataFrame([{**base, "type": "ST", "name": "ST A", "date": "2020-01-01",
                           "st_start_date": "2020-01-01", "st_end_date": None}]).to_parquet(
                root / "risk_warning.parquet")
            pd.DataFrame([{**base, "date": "2020-01-02", "suspension_type": "full-day",
                           "suspend_time": None, "resume_time": "09:41:00", "reason": "test"}]).to_parquet(
                root / "suspension.parquet")
            report, events, _, _ = instrument_identity.audit(root)

        self.assertNotIn("RESUME", set(events["event_type"]))
        self.assertEqual(report["resume_time_only_rows_ignored"], 1)
