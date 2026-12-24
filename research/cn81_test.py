import unittest

import pandas as pd

from . import cn81


class CN81Test(unittest.TestCase):
    def _monthly(self, values):
        return pd.DataFrame(values, columns=cn81.ASSETS,
                            index=[f"2017{month:02d}" for month in range(1, len(values) + 1)])

    def test_brake_exits_and_reenters_on_completed_month(self):
        monthly = self._monthly([[100, 100, 100, 100, 100, 100]] * 9 +
                                [[101, 100, 100, 100, 100, 100],
                                 [90, 100, 100, 100, 100, 100],
                                 [101, 100, 100, 100, 100, 100]])
        self.assertEqual(cn81._market_brake_target(monthly, monthly.index[-2]), {})
        self.assertEqual(set(cn81._market_brake_target(monthly, monthly.index[-1])), set(cn81.ASSETS))

    def test_future_month_does_not_change_prior_plan(self):
        calendar = [day.strftime("%Y%m%d") for day in pd.date_range("2017-01-03", "2018-02-01", freq="B")]
        index = pd.MultiIndex.from_product([calendar, cn81.ASSETS], names=["day", "symbol"])
        panel = pd.DataFrame({"close": 100.0, "adj_factor": 1.0}, index=index)
        original = cn81.plans(calendar, panel)
        altered = panel.copy()
        altered.loc[("20180201", slice(None)), "close"] = 1000.0
        self.assertEqual(original, cn81.plans(calendar, altered))


if __name__ == "__main__":
    unittest.main()
