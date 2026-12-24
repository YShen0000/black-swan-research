import unittest

import pandas as pd

from . import cn82


class CN82Test(unittest.TestCase):
    def test_target_never_leverages(self):
        prices = pd.DataFrame(100.0, index=pd.date_range("2020-01-01", periods=80), columns=cn82.ASSETS)
        prices.iloc[-1] *= 1.01
        target = cn82._vol_target(prices, prices.index[-1].strftime("%Y-%m-%d"))
        self.assertLessEqual(sum(target.values()), 1.0)
        self.assertTrue(all(value >= 0 for value in target.values()))

    def test_future_quote_does_not_change_prior_volatility(self):
        dates = pd.date_range("2020-01-01", periods=80, freq="B")
        base = pd.DataFrame(100.0, index=dates, columns=cn82.ASSETS)
        before = cn82._vol_target(base, dates[-2].strftime("%Y-%m-%d"))
        altered = base.copy()
        altered.iloc[-1] *= 100
        self.assertEqual(before, cn82._vol_target(altered, dates[-2].strftime("%Y-%m-%d")))


if __name__ == "__main__":
    unittest.main()
