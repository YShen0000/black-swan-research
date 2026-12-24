import unittest

import pandas as pd

from . import cn78


class CN78Test(unittest.TestCase):
    def test_month_end_signals_exclude_incomplete_month(self):
        self.assertEqual(cn78.month_end_signals(["20180130", "20180131", "20180201"]), ["20180131"])

    def test_risk_budget_plan_uses_only_history_through_signal(self):
        calendar = [day.strftime("%Y%m%d") for day in pd.date_range("2017-01-03", "2018-02-01", freq="B")]
        index = pd.MultiIndex.from_product([calendar, cn78.ASSETS], names=["day", "symbol"])
        values = []
        for day_index, _ in enumerate(calendar):
            values.extend([100. + day_index + day_index % 3,
                           100. + day_index * 2. + (day_index % 5),
                           100. + day_index * 3. + (day_index % 7)])
        panel = pd.DataFrame({"close": values, "adj_factor": 1.}, index=index)
        plan = cn78.risk_budget_plan(calendar, panel, 0.5)
        altered = panel.copy()
        altered.loc[("20180201", slice(None)), "close"] *= 100.
        self.assertEqual(plan, cn78.risk_budget_plan(calendar, altered, 0.5))
        self.assertLessEqual(sum(plan["20180131"].values()), 1.0 + 1e-12)


if __name__ == "__main__":
    unittest.main()
