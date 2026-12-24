import unittest

import pandas as pd

from . import cn80


class CN80Test(unittest.TestCase):
    def _monthly(self, rows):
        return pd.DataFrame(rows, columns=cn80.ASSETS,
                            index=[f"2017{month:02d}" for month in range(1, len(rows) + 1)])

    def test_month_end_signals_execute_only_after_completed_month(self):
        self.assertEqual(cn80.month_end_signals(["20180130", "20180131", "20180201"]), ["20180131"])

    def test_post_signal_quotes_do_not_change_prior_plan(self):
        calendar = [day.strftime("%Y%m%d") for day in pd.date_range("2017-01-03", "2018-02-01", freq="B")]
        index = pd.MultiIndex.from_product([calendar, cn80.ASSETS], names=["day", "symbol"])
        values = []
        for i, _ in enumerate(calendar):
            values.extend([100.0 + i, 101.0 + i * .5, 102.0 + i * .25,
                           103.0 + i * .1, 104.0 + i * .2, 105.0 + i * .3])
        panel = pd.DataFrame({"close": values, "adj_factor": 1.0}, index=index)
        original = cn80.plans(calendar, panel)
        altered = panel.copy()
        altered.loc[("20180201", slice(None)), "close"] *= 100.0
        self.assertEqual(original, cn80.plans(calendar, altered))

    def test_dual_rule_requires_breadth_and_selects_top_three(self):
        monthly = self._monthly([
            [100, 100, 100, 100, 100, 100],
            [101, 99, 102, 98, 101, 99],
            [102, 98, 104, 97, 102, 98],
            [103, 97, 106, 96, 103, 97],
            [104, 96, 108, 95, 104, 96],
            [105, 95, 110, 94, 105, 95],
            [106, 94, 112, 93, 106, 94],
        ])
        target = cn80._dual_target(monthly, monthly.index[-1])
        self.assertEqual(target, {"159915.SZ": 1 / 3, "510300.SH": 1 / 3, "511010.SH": 1 / 3})
        monthly.iloc[-1, 3:] = [80, 80, 80]
        self.assertEqual(cn80._dual_target(monthly, monthly.index[-1]), {})


if __name__ == "__main__":
    unittest.main()
