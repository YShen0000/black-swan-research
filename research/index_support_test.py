import unittest

import numpy as np
import pandas as pd

from . import index_support


class IndexSupportTest(unittest.TestCase):
    def test_no_entry_before_full_lookback_drawdown(self):
        calendar = pd.date_range("2015-01-01", periods=900, freq="B").strftime("%Y%m%d").tolist()
        prices = pd.Series(100.0, index=calendar)
        prices.iloc[-1] = 89.0
        frame = pd.DataFrame({"close": prices, "price": prices}, index=calendar)
        plan = index_support.support_t_plan(frame, calendar)
        self.assertEqual(plan[calendar[-2]], {})
        self.assertEqual(plan[calendar[-1]], {index_support.INDEX: 0.5})

    def test_tactical_weight_is_bounded(self):
        calendar = pd.date_range("2017-01-01", periods=500, freq="B").strftime("%Y%m%d").tolist()
        prices = pd.Series(np.linspace(100, 150, len(calendar)), index=calendar)
        prices.iloc[-1] *= 0.97
        frame = pd.DataFrame({"close": prices, "price": prices}, index=calendar)
        plan = index_support.support_t_plan(frame, calendar)
        self.assertTrue(plan)
        self.assertTrue(all(weight in ({}, {index_support.INDEX: 0.5}, {index_support.INDEX: 1.0})
                                for weight in plan.values()))

    def test_future_prices_do_not_change_earlier_plan(self):
        calendar = pd.date_range("2017-01-01", periods=520, freq="B").strftime("%Y%m%d").tolist()
        prices = pd.Series(np.linspace(100, 150, len(calendar)), index=calendar)
        frame = pd.DataFrame({"close": prices, "price": prices}, index=calendar)
        original = index_support.support_t_plan(frame, calendar)
        changed = frame.copy()
        changed.iloc[-1, changed.columns.get_loc("price")] *= 100
        altered = index_support.support_t_plan(changed, calendar)
        cutoff = calendar[-2]
        self.assertEqual(original[cutoff], altered[cutoff])


if __name__ == "__main__":
    unittest.main()
