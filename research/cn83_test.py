import unittest
from unittest import mock

import pandas as pd

from . import cn83


class CN83Test(unittest.TestCase):
    def test_plans_skip_warmup_but_keep_later_month_end(self):
        monthly = pd.DataFrame(
            100.0,
            index=[f"2020{month:02d}" for month in range(1, 13)],
            columns=cn83.ASSETS,
        )
        prices = pd.DataFrame(
            100.0,
            index=pd.date_range("2020-01-01", periods=260, freq="B"),
            columns=cn83.ASSETS,
        )
        with mock.patch.object(cn83.cn80, "adjusted_monthly", return_value=monthly), \
                mock.patch.object(cn83.cn82, "_daily_prices", return_value=prices), \
                mock.patch.object(cn83.cn80, "month_end_signals", return_value=["20200630", "20201231"]), \
                mock.patch.object(cn83, "_vol_target", return_value={"selected": 1.0}), \
                mock.patch.object(cn83.cn82, "_vol_target", return_value={"control": 1.0}):
            result = cn83.plans([], pd.DataFrame())
        self.assertEqual(list(result["CN83:MOM3_VOL12"]), ["20201231"])
        self.assertEqual(list(result["CN83:CN82_CONTROL"]), ["20201231"])

    def test_selected_is_empty_during_momentum_warmup(self):
        dates = [f"2020{month:02d}" for month in range(1, 7)]
        monthly = pd.DataFrame(100.0, index=dates, columns=cn83.ASSETS)
        self.assertEqual(cn83._selected(monthly, dates[-1] + "31"), ())

    def test_selected_is_empty_when_breadth_gate_fails(self):
        dates = [f"2020{month:02d}" for month in range(1, 8)]
        monthly = pd.DataFrame(100.0, index=dates, columns=cn83.ASSETS)
        monthly.iloc[-1, :2] = 90.0
        self.assertEqual(cn83._selected(monthly, dates[-1] + "31"), ())

    def test_target_never_leverages(self):
        dates = pd.date_range("2020-01-01", periods=80, freq="B")
        prices = pd.DataFrame(100.0, index=dates, columns=cn83.ASSETS[:3])
        prices.iloc[-1] *= 1.01
        target = cn83._vol_target(prices, dates[-1].strftime("%Y-%m-%d"), tuple(prices.columns))
        self.assertLessEqual(sum(target.values()), 1.0)
        self.assertTrue(all(value >= 0 for value in target.values()))

    def test_future_quote_does_not_change_prior_target(self):
        dates = pd.date_range("2020-01-01", periods=80, freq="B")
        base = pd.DataFrame(100.0, index=dates, columns=cn83.ASSETS[:3])
        selected = tuple(base.columns)
        before = cn83._vol_target(base, dates[-2].strftime("%Y-%m-%d"), selected)
        altered = base.copy()
        altered.iloc[-1] *= 100
        self.assertEqual(before, cn83._vol_target(altered, dates[-2].strftime("%Y-%m-%d"), selected))


if __name__ == "__main__":
    unittest.main()
