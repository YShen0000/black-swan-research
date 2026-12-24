import unittest

import pandas as pd

from .freeze import recent_dividend_rows
from .freeze import candles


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


class FreezeCandlesChunkTest(unittest.TestCase):
    def test_long_request_is_split_before_calling_daily_endpoint(self):
        calls = []

        class API:
            def etf_candlesticks_batch(self, **kwargs):
                calls.append(kwargs)
                start = pd.to_datetime(kwargs['since_ts_millis'], unit='ms', utc=True)
                day = int(start.tz_convert('Asia/Shanghai').strftime('%Y%m%d'))
                item = {'ts_millis': kwargs['since_ts_millis'], 'open': 1, 'high': 1,
                        'low': 1, 'close': 1, 'volume': 1, 'turnover': 1}
                return pd.DataFrame([{'symbol': '510300.SH', 'items': [item], 'total': 1}])

        result = candles(API(), ['510300.SH'], '20250101', '20261224', 'etf')
        self.assertGreater(len(calls), 1)
        self.assertEqual(len(result), len(calls))
