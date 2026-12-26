import json
import tempfile
import unittest
from pathlib import Path

from . import paper_etf
from . import paper_snapshot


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
        with self.assertRaisesRegex(ValueError, "Frozen snapshot 19000101 is not a complete formal snapshot"):
            paper_etf.build_preview("19000101", 10000, "P0", frozen=True)

    def test_snapshot_inventory_separates_incomplete_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / 'cache'
            complete = cache / '20260102'
            incomplete = cache / '20260103'
            complete.mkdir(parents=True)
            incomplete.mkdir(parents=True)
            (complete / 'cn01.parquet').write_bytes(b'panel')
            for name in paper_snapshot.REQUIRED_FILES:
                if name == 'cn01.parquet':
                    continue
                (complete / name).write_text('{}', encoding='utf8')
            (complete / 'cn01.json').write_text(
                json.dumps({'end': '20260102', 'sha256': paper_snapshot._digest(complete / 'cn01.parquet')}),
                encoding='utf8')
            (incomplete / 'cn01.json').write_text('{}', encoding='utf8')
            rows = paper_snapshot.inventory(Path(folder))
            self.assertEqual([row['snapshot'] for row in rows if row['accepted']], ['20260102'])
            self.assertEqual(rows[1]['snapshot'], '20260102')
            self.assertEqual(rows[0]['status'], 'incomplete')


if __name__ == "__main__":
    unittest.main()
