import unittest

from .capital_adaptive import feasible_weights


class CapitalAdaptiveTest(unittest.TestCase):
    prices = {'A.SH': 10.0, 'B.SH': 150.0, 'C.SH': 20.0}

    def test_redistributes_only_infeasible_target(self):
        result = feasible_weights(10_000, {'A.SH': 0.5, 'B.SH': 0.5}, self.prices,
                                  lot_fn=lambda _: 100)
        self.assertEqual(result, {'A.SH': 1.0})

    def test_preserves_risky_budget_when_all_are_feasible(self):
        result = feasible_weights(100_000, {'A.SH': 0.4, 'B.SH': 0.6}, self.prices,
                                  lot_fn=lambda _: 100)
        self.assertEqual(result, {'A.SH': 0.4, 'B.SH': 0.6})

    def test_returns_cash_when_no_target_can_buy_one_lot(self):
        self.assertEqual(feasible_weights(10_000, {'B.SH': 1.0}, self.prices,
                                          lot_fn=lambda _: 100), {})


if __name__ == '__main__':
    unittest.main()
