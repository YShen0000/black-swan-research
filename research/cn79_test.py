import unittest

import pandas as pd

from . import cn79


class CN79Test(unittest.TestCase):
    def _panel(self, calendar):
        index = pd.MultiIndex.from_product([calendar, cn79.ASSETS], names=["day", "symbol"])
        values = []
        for i, _ in enumerate(calendar):
            values.extend([100.0 + i, 100.0 + i * 0.5, 100.0 + i * 0.25])
        return pd.DataFrame({"close": values, "adj_factor": 1.0}, index=index)

    def test_month_end_signals_execute_only_after_completed_month(self):
        self.assertEqual(cn79.month_end_signals(["20180130", "20180131", "20180201"]), ["20180131"])

    def test_absolute_trend_is_not_affected_by_post_signal_quote(self):
        calendar = [day.strftime("%Y%m%d") for day in pd.date_range("2017-01-03", "2018-02-01", freq="B")]
        panel = self._panel(calendar)
        original = cn79.plans(calendar, panel)
        altered = panel.copy()
        altered.loc[("20180201", slice(None)), "close"] *= 100.0
        self.assertEqual(original, cn79.plans(calendar, altered))

    def test_relative_strength_requires_two_positive_winners(self):
        monthly = pd.DataFrame(
            [[100.0, 100.0, 100.0]] * 12 + [[110.0, 90.0, 105.0]],
            index=[f"{year:04d}{month:02d}" for year in range(2017, 2018) for month in range(1, 14)][:13],
            columns=cn79.ASSETS,
        )
        self.assertEqual(cn79._relative_target(monthly, monthly.index[-1]), {"510300.SH": 0.5, "518880.SH": 0.5})
        monthly.iloc[-1, 0] = 95.0
        self.assertEqual(cn79._relative_target(monthly, monthly.index[-1]), {})


if __name__ == "__main__":
    unittest.main()
