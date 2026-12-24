import unittest

import pandas as pd

from . import cn77


class CN77Test(unittest.TestCase):
    def test_month_end_signals_exclude_incomplete_month(self):
        self.assertEqual(cn77.month_end_signals(["20180130", "20180131", "20180201"]), ["20180131"])

    def test_inverse_vol_plan_uses_only_history_through_signal(self):
        calendar = [day.strftime("%Y%m%d") for day in pd.date_range("2017-01-03", "2018-02-01", freq="B")]
        index = pd.MultiIndex.from_product([calendar, cn77.ASSETS], names=["day", "symbol"])
        values = []
        for day_index, _ in enumerate(calendar):
            values.extend([100. + day_index, 100. + day_index * 2., 100. + day_index * 3.])
        panel = pd.DataFrame({"close": values, "adj_factor": 1.}, index=index)
        plan = cn77.inverse_vol_plan(calendar, panel)
        signal = "20180131"
        altered = panel.copy()
        altered.loc[("20180201", slice(None)), "close"] *= 100.
        self.assertEqual(plan, cn77.inverse_vol_plan(calendar, altered))
        self.assertIn(signal, plan)


if __name__ == "__main__":
    unittest.main()
