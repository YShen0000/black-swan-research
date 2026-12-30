import tempfile
import unittest
from pathlib import Path

import pandas as pd

from .route_b_available_at import audit


class RouteBAvailableAtTest(unittest.TestCase):
    def test_missing_available_at_is_explicit_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pd.DataFrame({
                "old_code": ["000022"], "new_code": ["001872"],
                "market": ["SZ"], "new_code_start": ["20181201"],
            }).to_parquet(root / "code_change_timeline.parquet")
            pd.DataFrame({
                "stock_code": ["000022.SZ"], "announcement_time": ["2018-11-30"],
                "announcement_title": ["code change"], "url_hash": ["x"],
            }).to_parquet(root / "market_announcements.parquet")
            report = audit(root, root / "out")
        self.assertEqual(report["available_at_rows"], 0)
        self.assertEqual(report["fixed_sample"]["matched_pairs"], 1)
        self.assertEqual(
            report["decision"],
            "evidence-only; Route B remains blocked and no stock return, factor, Barra, optimizer, ML or Swan Beta backtest is admitted",
        )

    def test_explicit_available_at_is_counted_but_does_not_admit_gate(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pd.DataFrame({
                "available_at": ["2026-01-01 10:00:00"],
                "effective_at": ["2026-01-02"],
            }).to_parquet(root / "names.parquet")
            report = audit(root, root / "out")
        self.assertEqual(report["available_at_rows"], 1)
        names = next(row for row in report["tables"] if row["table"] == "names")
        self.assertEqual(names["available_at_non_null"], 1)
        self.assertEqual(report["decision"].split(";")[0], "evidence-only")

    def test_future_available_at_suffix_is_excluded_by_cutoff(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pd.DataFrame({
                "available_at": ["2026-01-01 10:00:00", "2026-02-01 10:00:00"],
                "effective_at": ["2026-01-02", "2026-02-02"],
            }).to_parquet(root / "names.parquet")
            before = audit(root, root / "before", as_of="2026-01-31")
            pd.DataFrame({
                "available_at": ["2026-01-01 10:00:00", "2026-02-01 10:00:00", "2026-03-01 10:00:00"],
                "effective_at": ["2026-01-02", "2026-02-02", "2026-03-02"],
            }).to_parquet(root / "names.parquet")
            after = audit(root, root / "after", as_of="2026-01-31")

        before_names = next(row for row in before["tables"] if row["table"] == "names")
        after_names = next(row for row in after["tables"] if row["table"] == "names")
        self.assertEqual(before_names["rows"], after_names["rows"])
        self.assertEqual(before_names["available_at_non_null"], after_names["available_at_non_null"])
        self.assertEqual(after_names["source_rows"], 3)
        self.assertTrue(after_names["cutoff_applied"])
        self.assertEqual(before["available_at_rows"], after["available_at_rows"])
        self.assertFalse(after["decision"].startswith("passed"))

