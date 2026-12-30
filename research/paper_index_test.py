import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd

from . import index_track, paper_index


class PaperIndexTest(unittest.TestCase):
    def test_build_preview_is_read_only(self):
        dates = pd.bdate_range(end="2025-01-31", periods=260).strftime("%Y%m%d")
        data = pd.DataFrame({"price": 4., "close_510300.SH": 4.}, index=dates)
        with TemporaryDirectory() as folder, patch.object(paper_index, "inputs", return_value=(
                data, [dates[-1], "20250203"], "test")):
            table, report = paper_index.build_preview("20250203", 10000, "B")
            self.assertTrue(report["read_only"])
            self.assertFalse(report["broker_order_submitted"])
            self.assertEqual(report["weights"], {index_track.INDEX: 1.0})
            self.assertIn("CASH", set(table.symbol))

    def test_run_default_output_uses_report_signal(self):
        dates = pd.bdate_range(end="2025-01-31", periods=260).strftime("%Y%m%d")
        data = pd.DataFrame({"price": 4., "close_510300.SH": 4.}, index=dates)
        with TemporaryDirectory() as folder, patch.object(paper_index, "inputs", return_value=(
                data, [dates[-1], "20250203"], "test")):
            table, report = paper_index.run("20250203", 10000, "B")
            output = paper_index.ROOT / f"paper_index_B_{report['signal']}.csv"
            self.assertTrue(output.is_file())
            output.unlink()
            output.with_suffix(".json").unlink()

    def test_b_is_always_full_index(self):
        data = pd.DataFrame({"price": [100.0] * 260},
                            index=[f"2020{day:04d}" for day in range(1, 261)])
        self.assertEqual(paper_index.weights(data, data.index[-1], "B"), {index_track.INDEX: 1.0})

    def test_s_does_not_activate_before_pressure_event(self):
        index = pd.date_range("2020-01-01", periods=260, freq="D").strftime("%Y%m%d")
        data = pd.DataFrame({"price": 100.0}, index=index)
        self.assertEqual(paper_index.weights(data, index[-1], "S"), {})

    def test_target_policy_rejects_unknown_variant(self):
        data = pd.DataFrame({"price": [100.0] * 260},
                            index=[f"2020{day:04d}" for day in range(1, 261)])
        with self.assertRaises(ValueError):
            paper_index.weights(data, data.index[-1], "unknown")

    def test_monthly_trend_uses_calendar_not_execution_price(self):
        dates = pd.bdate_range(end="2025-01-31", periods=260).strftime("%Y%m%d")
        data = pd.DataFrame({"price": range(1, 261)}, index=dates)
        data.loc["20250203"] = 0.01
        self.assertEqual(paper_index.weights(data, dates[-1], "T", execution="20250203"),
                         {index_track.INDEX: 1.0})

    def test_trend_normalizes_string_prices_from_ftshare_endpoint(self):
        dates = pd.bdate_range(end="2025-01-31", periods=260).strftime("%Y%m%d")
        data = pd.DataFrame({"price": [str(value) for value in range(1, 261)]}, index=dates)
        self.assertEqual(paper_index.weights(data, dates[-1], "T"),
                         {index_track.INDEX: 1.0})

    def test_cash_target_prices_exiting_holdings_at_signal(self):
        dates = pd.bdate_range(end="2025-01-31", periods=260).strftime("%Y%m%d")
        data = pd.DataFrame({"price": 4., "close_510300.SH": 4.}, index=dates)
        with TemporaryDirectory() as folder, patch.object(paper_index, "inputs", return_value=(
                data, [dates[-1], "20250203"], "test")):
            holdings = Path(folder) / "holdings.csv"
            holdings.write_text("symbol,qty\n510300.SH,100\nCASH,9600\n")
            result, _ = paper_index.run("20250203", 10000, "S", holdings=holdings,
                                        output=Path(folder) / "preview.csv")
            self.assertEqual(result.set_index("symbol").loc[index_track.INDEX, "change"], -100)

    def test_missing_frozen_snapshot_has_actionable_error(self):
        with self.assertRaisesRegex(ValueError, "Frozen snapshot 19000101 is not a complete formal snapshot"):
            paper_index.build_preview("19000101", 10000, "B", frozen=True)


if __name__ == "__main__":
    unittest.main()
