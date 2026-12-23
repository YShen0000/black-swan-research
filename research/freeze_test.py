import unittest

import pandas as pd

from .freeze import recent_dividend_rows


class FreezeDividendBoundaryTest(unittest.TestCase):
    def test_api_history_is_limited_to_uncovered_dates(self):
        records = pd.DataFrame([
            {"symbol": "000001.SZ", "ex_dividend_date": "2026-09-30", "cash_dividend_ratio": 1,
             "bonus_issue_ratio": 0, "bonus_issue_from_capital_reserves_ratio": 0},
            {"symbol": "000001.SZ", "ex_dividend_date": "2026-10-23", "cash_dividend_ratio": 2,
             "bonus_issue_ratio": 0, "bonus_issue_from_capital_reserves_ratio": 0},
        ])
        result = recent_dividend_rows(records, "20261001")
        self.assertEqual(result.day.tolist(), ["20261023"])

    def test_empty_api_history_keeps_schema(self):
        records = pd.DataFrame(columns=["symbol", "ex_dividend_date", "cash_dividend_ratio",
                                        "bonus_issue_ratio", "bonus_issue_from_capital_reserves_ratio"])
        result = recent_dividend_rows(records, "20261001")
        self.assertEqual(list(result.columns), ["symbol", "day", "cash_dividend_ratio",
                                                "bonus_issue_ratio", "bonus_issue_from_capital_reserves_ratio"])
