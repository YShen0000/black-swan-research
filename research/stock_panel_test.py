import unittest

import pandas as pd

from .stock_panel import eligible, pool_for_day


class StockPanelTest(unittest.TestCase):
    def setUp(self):
        self.manifest = {"pools": {"2026": {"asof": "20251231", "stocks": ["600000.SH", "300001.SZ"]}}}
        rows = [
            ("20261215", "600000.SH", 10, 11, 9, 10.5, 100, 1050, False, 1, 0, 0, False),
            ("20261215", "300001.SZ", 10, 11, 9, 10.5, 100, 1050, True, 1, 0, 0, False),
            ("20261215", "000001.SZ", 10, 11, 9, 10.5, 100, 1050, False, 1, 0, 0, False),
        ]
        self.panel = pd.DataFrame(rows, columns=["day", "symbol", "open", "high", "low", "close", "volume",
                                                 "turnover", "st", "adj_factor", "split", "dividend", "suspended"])
        self.panel = self.panel.set_index(["day", "symbol"])

    def test_pool_is_asof_safe(self):
        self.assertEqual(pool_for_day("20261215", self.manifest), {"600000.SH", "300001.SZ"})
        with self.assertRaises(ValueError):
            pool_for_day("20251231", self.manifest)

    def test_eligibility_excludes_st_and_outside_pool(self):
        result = eligible(self.panel, "20261215", self.manifest)
        self.assertEqual(list(result.index), ["600000.SH"])

    def test_missing_day_keeps_explicit_validation_error(self):
        with self.assertRaisesRegex(ValueError, "no panel rows for 20261216"):
            eligible(self.panel, "20261216", self.manifest)


if __name__ == "__main__":
    unittest.main()
