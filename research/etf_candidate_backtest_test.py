import unittest

import pandas as pd

from . import etf_candidate_backtest as backtest


class CandidateBacktestTest(unittest.TestCase):
    def test_metrics_and_fee_are_finite(self):
        index = pd.date_range("2020-07-27", periods=30, freq="B")
        wealth = pd.Series(100 + pd.Series(range(len(index)), index=index), index=index, dtype=float)
        result = backtest._metrics(wealth)
        self.assertGreater(result["cagr"], 0)
        self.assertEqual(result["max_drawdown"], 0)
        self.assertGreater(backtest._fee(1000, 1), 0)

    def test_replay_respects_whole_lots_and_capital(self):
        days = pd.date_range("2020-07-27", periods=40, freq="B")
        rows = []
        for i, day in enumerate(days):
            for symbol in (backtest.STOCK, backtest.SYMBOLS[0]):
                price = 10 + i * .01
                rows.append({"day": day, "symbol": symbol, "open": price,
                             "close": price, "adj_factor": 1.})
        prices = backtest._panel(pd.DataFrame(rows))
        result = backtest.replay(prices, backtest.SYMBOLS[0], 10_000, "base")
        self.assertEqual(result["candidate"], backtest.SYMBOLS[0])
        self.assertGreaterEqual(result["average_cash"], 0)
        self.assertGreaterEqual(result["trades"], 2)
