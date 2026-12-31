import tempfile
import unittest
from unittest import mock
from pathlib import Path

import pandas as pd

from . import free_source_audit


class FreeSourceAuditTest(unittest.TestCase):
    def test_quark_root_auto_detects_documented_alternate_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            alternate = root / "a-stock-data"
            (alternate / "reference").mkdir(parents=True)
            with mock.patch.object(free_source_audit, "DEFAULT_QUARK_ROOT", root / "a-stock-quark-data"), \
                    mock.patch.object(free_source_audit, "ALTERNATE_QUARK_ROOT", alternate):
                self.assertEqual(free_source_audit.resolve_quark_root(), alternate)

    def test_missing_sources_fail_closed_and_are_read_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            before = sorted(root.iterdir())
            report = free_source_audit.audit(factor_repo=root, at="2026-12-25T00:00:00+00:00")
            self.assertEqual(report["status"], "missing")
            self.assertFalse(report["route_b_admission"])
            self.assertFalse(report["broker_order_submitted"])
            self.assertEqual(before, sorted(root.iterdir()))
            self.assertEqual(report["checked_at"], "2026-12-25T00:00:00+00:00")

    def test_invalid_parquet_is_not_admitted(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "external/free/rights_issue.parquet"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"not parquet")
            report = free_source_audit.audit(factor_repo=root)
            item = next(row for row in report["files"] if row["id"] == "akshare_rights_issue")
            self.assertEqual(item["status"], "invalid")
            self.assertFalse(report["route_b_admission"])

    def test_optional_a_stock_quark_mirror_is_fail_closed(self):
        with tempfile.TemporaryDirectory() as factor, tempfile.TemporaryDirectory() as quark:
            report = free_source_audit.audit(factor_repo=Path(factor), quark_root=Path(quark),
                                             at="2026-12-25T00:00:00+00:00")
            item = next(row for row in report["files"] if row["id"] == "a_stock_quark_share_capital")
            self.assertEqual(item["status"], "missing")
            self.assertEqual(item["root"], str(quark))
            self.assertFalse(report["route_b_admission"])

    def test_baostock_daily_cache_is_inventory_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cache = root / "external/free/_cache"
            cache.mkdir(parents=True)
            pd.DataFrame({
                "date": ["2020-01-02", "2020-01-03"],
                "code": ["sh.600000", "sh.600000"],
                "open": [10., 10.2], "high": [10.1, 10.3], "low": [9.9, 10.],
                "close": [10., 10.2], "preclose": [9.9, 10.],
                "volume": [100, 110], "amount": [1000., 1122.], "turn": [1., 1.1],
                "tradestatus": [1, 1], "pctChg": [1., 2.], "isST": [0, 0],
            }).to_parquet(cache / "sh.600000.parquet", index=False)
            report = free_source_audit.audit(factor_repo=root, quark_root=root / "quark",
                                             at="2026-12-25T00:00:00+00:00")
            item = next(row for row in report["files"] if row["id"] == "baostock_daily_cache")
            self.assertEqual(item["status"], "available")
            self.assertEqual(item["files"], 1)
            self.assertEqual(item["rows"], 2)
            self.assertEqual(item["date_range"], ["2020-01-02", "2020-01-03"])
            self.assertTrue(all(value == 0 for value in item["quality"].values()))
            self.assertFalse(report["route_b_admission"])

    def test_cache_reuses_unchanged_inventory_and_invalidates_after_write(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cache = root / "external/free/_cache"
            cache.mkdir(parents=True)
            frame = pd.DataFrame({
                "date": ["2020-01-02"], "code": ["sh.600000"], "close": [10.],
                "volume": [100], "tradestatus": [1], "isST": [0],
            })
            path = cache / "sh.600000.parquet"
            frame.to_parquet(path, index=False)
            with mock.patch.object(free_source_audit, "_describe_baostock_daily_cache",
                                   wraps=free_source_audit._describe_baostock_daily_cache) as describe:
                first = free_source_audit.audit(factor_repo=root, quark_root=root / "quark",
                                                at="2026-12-25T00:00:00+00:00")
                second = free_source_audit.audit(factor_repo=root, quark_root=root / "quark",
                                                 at="2026-12-25T00:00:00+00:00")
                self.assertEqual(describe.call_count, 1)
                second_daily = next(row for row in second["files"] if row["id"] == "baostock_daily_cache")
                second_daily["rows"] = 0
                cached = free_source_audit.audit(
                    factor_repo=root, quark_root=root / "quark", at="2026-12-25T00:00:00+00:00"
                )
                cached_daily = next(row for row in cached["files"] if row["id"] == "baostock_daily_cache")
                first_daily = next(row for row in first["files"] if row["id"] == "baostock_daily_cache")
                self.assertEqual(cached_daily["rows"], first_daily["rows"])
                frame.loc[1] = frame.iloc[0]
                frame.loc[1, "date"] = "2020-01-03"
                frame.to_parquet(path, index=False)
                free_source_audit.audit(factor_repo=root, quark_root=root / "quark",
                                        at="2026-12-25T00:00:00+00:00")
                self.assertEqual(describe.call_count, 2)


if __name__ == "__main__":
    unittest.main()
