import unittest

import pandas as pd

from .capital_adaptive_replay import _annual_returns, build_signal_plans, month_end_signals


class CapitalAdaptiveReplayTest(unittest.TestCase):
    def test_month_end_signals_are_completed_month_ends(self):
        calendar = ["20180130", "20180131", "20180201", "20180228", "20180301"]
        self.assertEqual(month_end_signals(calendar), ["20180131", "20180228"])

    def test_annual_returns_use_only_observed_days(self):
        wealth = pd.Series([1., 1.1, 1.21], index=["20200102", "20200103", "20210104"])
        result = _annual_returns(wealth)
        self.assertAlmostEqual(result["year_2020"], .1)
        self.assertAlmostEqual(result["year_2021"], .1)

    def test_signal_plans_do_not_need_future_rows(self):
        days = ["20180130", "20180131", "20180201", "20180228", "20180301"]
        symbols = ["510300.SH", "511010.SH", "518880.SH", "510500.SH", "159915.SZ", "510880.SH"]
        rows = []
        for day in days:
            for symbol in symbols:
                rows.append((day, symbol, 10., 10., 10., 10., 1.))
        panel = pd.DataFrame(rows, columns=["day", "symbol", "open", "high", "low", "close", "adj_factor"])
        panel = panel.set_index(["day", "symbol"])
        with self.assertRaises(ValueError):
            build_signal_plans(days, panel, 10_000)


if __name__ == "__main__":
    unittest.main()
