import unittest
from pathlib import Path

import pandas as pd

from .route_b_rights_evidence import FIELDS, assemble


class RouteBRightsEvidenceTest(unittest.TestCase):
    def setUp(self):
        source = Path("/tmp/source.parquet")
        self.sources = {key: (source.with_name(key), "a" * 64) for key in
                        ("large", "identity", "announcements", "dividends", "rights_issue", "share_change")}

    def _table(self):
        large = pd.DataFrame([{"symbol": "600000.SH", "day": "2021-12-31", "factor": 2.0}])
        identity = pd.DataFrame([{"old_code": "600001", "new_code": "600002", "market": "SH",
                                  "change_date": "2020-01-02", "strong_rows": 1}])
        announcements = pd.DataFrame([{"stock_code": "600001.SH", "announcement_time": "2020-01-01 00:00:00",
                                       "announcement_title": "代码变更"}])
        dividends = pd.DataFrame([{"symbol": "600000", "exchange": "SH", "ex_date": "2021-12-30",
                                   "cash_dividend_ratio": 0.1}])
        rights = pd.DataFrame([{"symbol": "600000", "exchange": "SH", "record_date": "2021-12-29",
                                "ratio": 0.1, "shares_offered": 100}])
        shares = pd.DataFrame([{"symbol": "600000", "exchange": "SH", "date": "2021-12-28",
                                "total_shares": 1000, "reason": "送股上市"}])
        return assemble(large, identity, announcements, dividends, rights, shares, self.sources)

    def test_schema_and_provenance(self):
        table = self._table()
        self.assertEqual(list(table.columns), FIELDS)
        self.assertTrue(table.source_path.notna().all())
        self.assertTrue(table.source_sha256.str.len().eq(64).all())

    def test_date_only_never_becomes_available(self):
        table = self._table()
        self.assertTrue(table.available_at.isna().all())
        self.assertTrue(table.published_at.isna().all())
        self.assertTrue(table.availability_status.eq("unproven").all())

    def test_compact_numeric_dates_are_calendar_dates_not_nanoseconds(self):
        large = self._table().iloc[0:0].copy()
        large = pd.DataFrame([{"symbol": "600000.SH", "day": 20211231, "factor": 2.0}])
        table = assemble(large, pd.DataFrame(columns=["old_code", "new_code", "market", "change_date"]),
                         pd.DataFrame(columns=["stock_code", "announcement_time"]),
                         pd.DataFrame(columns=["symbol", "exchange", "ex_date"]),
                         pd.DataFrame(columns=["symbol", "exchange", "record_date"]),
                         pd.DataFrame(columns=["symbol", "exchange", "date"]), self.sources)
        self.assertEqual(table.iloc[0].effective_date, pd.Timestamp("2021-12-31"))

    def test_no_code_merge_or_account_allocation(self):
        table = self._table()
        codes = table.loc[table.event_type.eq("CODE_CHANGE"), "symbol"].tolist()
        self.assertEqual(set(codes), {"600001.SH", "600002.SH"})
        self.assertTrue(table.allocation_shares.isna().all())
        self.assertTrue(table.holder_eligible.eq("unproven").all())


if __name__ == "__main__":
    unittest.main()
