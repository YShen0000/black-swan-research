import unittest

import pandas as pd

from .cn61 import _same_plan, _trend_signal


class CN61Test(unittest.TestCase):
    def test_same_plan_requires_identical_keys(self):
        self.assertTrue(_same_plan({"A": 0.5, "B": 0.5}, {"A": 0.5, "B": 0.5}))
        self.assertFalse(_same_plan({"A": 1.0}, {"A": 1.0, "B": 0.0}))

    def test_trend_uses_raw_close_and_waits_for_warmup(self):
        days = pd.date_range("2020-01-01", periods=205, freq="B").strftime("%Y%m%d")
        index = pd.MultiIndex.from_product([days, ["510300.SH"]], names=["day", "symbol"])
        panel = pd.DataFrame({"close": range(1, 206)}, index=index)
        signal = _trend_signal(panel)
        self.assertFalse(bool(signal.iloc[198]))
        self.assertTrue(bool(signal.iloc[-1]))


if __name__ == "__main__":
    unittest.main()
