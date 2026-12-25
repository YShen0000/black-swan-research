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

    def test_future_rows_cannot_change_a_past_signal(self):
        days = pd.date_range("2020-01-01", periods=310, freq="B").strftime("%Y%m%d")
        panel = pd.DataFrame({
            "day": list(days), "symbol": ["600000.SH"] * len(days),
            "close": [100. + i * .1 for i in range(len(days))],
            "turnover": [100.] * len(days),
            "adj_factor": [1.] * 300 + [1.5] * 10,
        }).set_index(["day", "symbol"])
        signal = days[270]
        full = features(panel).loc[signal]
        prefix = features(panel, asof=signal).loc[signal]
        pd.testing.assert_series_equal(full, prefix, check_names=True)


if __name__ == "__main__":
    unittest.main()
