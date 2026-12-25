import tempfile
import unittest
from pathlib import Path

from . import paper_etf


class PaperEtfTest(unittest.TestCase):
    def test_p3_removes_stock_etfs_after_two_weak_states(self):
        weights = {"510300.SH": 0.5, "518880.SH": 0.5}
        current = {"below_market": True}
        previous = {"below_market": True}
        self.assertEqual(paper_etf.p3_weights(current, previous, weights), {"518880.SH": 0.5})

    def test_p3_keeps_weights_without_two_weak_states(self):
        weights = {"510300.SH": 0.5, "518880.SH": 0.5}
        self.assertEqual(paper_etf.p3_weights({"below_market": True}, {"below_market": False}, weights), weights)

    def test_frozen_target_preview_is_read_only(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "target.csv"
            table, report = paper_etf.run("20261215", 10000, "P3", frozen=True, output=path)
            self.assertTrue(report["read_only"])
            self.assertFalse(report["broker_order_submitted"])
            self.assertTrue(path.is_file())
            self.assertEqual(len(table), len(set(table.symbol)))

    def test_build_preview_does_not_require_an_output_path(self):
        table, report = paper_etf.build_preview("20261215", 10000, "P0", frozen=True)
        self.assertEqual(report["source"], "frozen:20261215")
        self.assertTrue(report["read_only"])
        self.assertIn("symbol", table)

    def test_missing_frozen_snapshot_has_actionable_error(self):
        with self.assertRaisesRegex(ValueError, "Frozen snapshot 19000101 is missing"):
            paper_etf.build_preview("19000101", 10000, "P0", frozen=True)


if __name__ == "__main__":
    unittest.main()
