import unittest

import numpy as np
import pandas as pd

from . import index_track


class IndexTrackTest(unittest.TestCase):
    def test_month_ends_only_use_month_boundaries(self):
        calendar = ["20171228", "20171229", "20180102", "20180131", "20180201"]
        self.assertEqual(index_track.month_ends(calendar), ["20171229", "20180131"])

    def test_buy_hold_plan_is_one_asset_and_full_invested(self):
        plan = index_track.buy_hold_plan(["20171229", "20180102", "20180131", "20180201"])
        self.assertEqual(plan, {"20171229": {index_track.INDEX: 1.0}, "20180131": {index_track.INDEX: 1.0}})

    def test_core_t_is_bounded_and_uses_only_past_values(self):
        calendar = pd.date_range("2017-01-01", periods=500, freq="B").strftime("%Y%m%d").tolist()
        prices = pd.Series(np.linspace(1, 2, len(calendar)), index=calendar)
        frame = pd.DataFrame({"close": prices, "price": prices}, index=calendar)
        plan = index_track.core_t_plan(frame, calendar)
        self.assertTrue(plan)
        self.assertTrue(all(set(weights) <= {index_track.INDEX} for weights in plan.values()))
        self.assertTrue(all(0.5 <= weights[index_track.INDEX] <= 1.0 for weights in plan.values()))
        changed = frame.copy()
        changed.iloc[-1, changed.columns.get_loc("price")] *= 100
        changed_plan = index_track.core_t_plan(changed, calendar)
        cutoff = calendar[-2]
        self.assertEqual(plan[cutoff], changed_plan[cutoff])


if __name__ == "__main__":
    unittest.main()
