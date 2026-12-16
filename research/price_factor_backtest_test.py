import unittest
from types import SimpleNamespace

import pandas as pd

from .execution import simulate
from .price_factor_audit import features


class PriceFactorBacktestTest(unittest.TestCase):
    def test_features_use_adjusted_prices_when_available(self):
        days = pd.date_range("2020-01-01", periods=270, freq="B").strftime("%Y%m%d")
        panel = pd.DataFrame({
            "day": list(days), "symbol": ["600000.SH"] * len(days),
            "close": [100.] * len(days), "turnover": [100.] * len(days),
            "adj_factor": [1.] * 240 + [2.] * 30,
        }).set_index(["day", "symbol"])
        result = features(panel)
        self.assertGreater(result.loc[days[-1], ("momentum_12_1", "600000.SH")], 0)

    def test_missing_next_session_quote_is_rejected_not_future_filled(self):
        bar = SimpleNamespace(open=10., high=10., low=10., close=10., adj_factor=1.,
                               split=0., dividend=0., suspended=False)
        days = ["20200131", "20200203"]
        bars = {days[0]: {"600000.SH": bar}, days[1]: {}}
        flags = {day: set() for day in days}
        plan = {days[0]: {"600000.SH": 1.}}
        daily, orders, _, _ = simulate(100_000, plan, days, bars, flags)
        self.assertEqual(orders.iloc[0].status, "no_open")
        self.assertEqual(float(daily.wealth.iloc[-1]), 100_000.)


if __name__ == "__main__":
    unittest.main()
