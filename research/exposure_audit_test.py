import unittest

import pandas as pd

from . import exposure_audit


class ExposureAuditTest(unittest.TestCase):
    def test_previous_day_exposure_prevents_same_day_leak(self):
        payload = {
            "capital": 100,
            "scenario": "base",
            "days": ["20200101", "20200102", "20200103"],
            "strategies": {"S": ["strategy", "test"], "B:20200101": ["benchmark", "base"]},
            "accounts": {
                "S": {
                    "start": "20200101", "benchmark": "B:20200101",
                    "nav": [1.0, 1.0, 1.2], "cash_nav": [1.0, 1.0, 0.0],
                },
                "B:20200101": {
                    "start": "20200101", "nav": [1.0, 1.5, 1.2],
                    "cash_nav": [1.0, 0.0, 0.0],
                },
            },
        }
        row = exposure_audit.diagnostic(payload, "S")
        self.assertAlmostEqual(row["avg_exposure"], 0.5)
        self.assertLess(row["matched_cagr"], row["benchmark_cagr"])

    def test_class_proxy_uses_previous_day_exposure(self):
        payload = {
            "capital": 100,
            "scenario": "base",
            "days": ["20200101", "20200102", "20200103"],
            "strategies": {"S": ["strategy", "test"], "B:20200101": ["benchmark", "base"]},
            "accounts": {
                "S": {
                    "start": "20200101", "benchmark": "B:20200101",
                    "nav": [1.0, 1.0, 1.2], "cash_nav": [1.0, 1.0, 0.0],
                    "exposure_status": "classified",
                    "exposure_series": {"stock": [0., 1., 0.], "bond": [0., 0., 0.],
                                         "gold": [0., 0., 0.], "cash": [1., 0., 1.]},
                },
                "B:20200101": {
                    "start": "20200101", "nav": [1.0, 1.5, 1.2],
                    "cash_nav": [1.0, 0.0, 0.0],
                },
            },
        }
        returns = {name: pd.Series(values, index=pd.DatetimeIndex(payload["days"]))
                   for name, values in {"stock": [0., .1, .2], "bond": [0., 0., 0.],
                                        "gold": [0., 0., 0.], "cash": [0., 0., 0.]}.items()}
        row = exposure_audit.diagnostic(payload, "S", returns)
        self.assertAlmostEqual(row["stock_proxy_contribution"], .2)
        self.assertAlmostEqual(row["gold_proxy_contribution"], 0.)


if __name__ == "__main__":
    unittest.main()
