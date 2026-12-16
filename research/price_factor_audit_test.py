import unittest

import pandas as pd

from .price_factor_audit import features, month_ends


class PriceFactorAuditTest(unittest.TestCase):
    def test_month_ends_are_last_observed_days(self):
        self.assertEqual(month_ends(["20260102", "20260130", "20260202"]), ["20260130", "20260202"])

    def test_features_use_lagged_windows(self):
        days = pd.date_range("2020-01-01", periods=270, freq="B").strftime("%Y%m%d")
        panel = pd.DataFrame({
            "day": list(days), "symbol": ["600000.SH"] * len(days),
            "close": range(1, len(days) + 1), "turnover": [100.] * len(days),
        }).set_index(["day", "symbol"])
        result = features(panel)
        self.assertTrue(result.loc[days[252], ("momentum_12_1", "600000.SH")] > 0)
        self.assertTrue(pd.isna(result.loc[days[20], ("turnover20", "600000.SH")]) is False)


if __name__ == "__main__":
    unittest.main()
