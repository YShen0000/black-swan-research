import tempfile
import unittest
from pathlib import Path

import pandas as pd

from . import quark_source_audit


class QuarkSourceAuditTest(unittest.TestCase):
    def test_missing_reference_tables_are_explicit_and_blocked(self):
        with tempfile.TemporaryDirectory() as temp:
            report = quark_source_audit.audit(quark_root=Path(temp), at="2026-12-31T00:00:00+08:00")
            self.assertEqual(report["status"], "missing")
            self.assertFalse(report["semantic_ready"])
            self.assertFalse(report["route_b_admission"])
            self.assertEqual(report["checked_at"], "2026-12-31T00:00:00+08:00")

    def test_reference_tables_pass_basic_schema_and_date_semantics(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            reference = root / "reference"
            reference.mkdir()
            pd.DataFrame({
                "symbol": ["600000.XSHG"], "exchange": ["XSHG"], "board": ["main"],
                "list_date": ["2000-01-01"], "delist_date": [None],
                "first_bar_date": ["2000-01-04"], "last_bar_date": ["2026-12-30"],
            }).to_parquet(reference / "securities_master.parquet", index=False)
            pd.DataFrame({
                "symbol": ["600000.XSHG"], "ann_date": ["2020-01-02"],
                "available_date": ["2020-01-03"], "change_date": ["2020-01-10"],
                "total_shares": [1_000_000.],
            }).to_parquet(reference / "share_capital.parquet", index=False)
            pd.DataFrame({
                "legacy_code": ["430001"], "current_code": ["920001.XBSE"],
                "switch_date": ["2021-11-15"], "conflict_flag": [False],
            }).to_parquet(reference / "bse_code_map.parquet", index=False)
            report = quark_source_audit.audit(quark_root=root)
            self.assertEqual(report["status"], "ready")
            self.assertTrue(report["semantic_ready"])
            self.assertEqual({row["rows"] for row in report["files"]}, {1})

    def test_future_available_date_order_violation_is_invalid(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            reference = root / "reference"
            reference.mkdir()
            pd.DataFrame({
                "symbol": ["600000.XSHG"], "ann_date": ["2020-01-03"],
                "available_date": ["2020-01-02"], "change_date": ["2020-01-10"],
                "total_shares": [1_000_000.],
            }).to_parquet(reference / "share_capital.parquet", index=False)
            report = quark_source_audit.audit(quark_root=root)
            item = next(row for row in report["files"] if row["id"] == "a_stock_quark_share_capital")
            self.assertEqual(item["status"], "invalid")
            self.assertEqual(item["order_violations"]["available_before_announcement"], 1)
            self.assertFalse(report["route_b_admission"])


if __name__ == "__main__":
    unittest.main()
