import unittest

from .cn42 import ETF_FRACTION, SCENARIOS, STOCK_FRACTION, STOCK_SEATS
from .execution import reserve_buy
from .model import min_shares


class CN42Test(unittest.TestCase):
    def test_preregistered_capital_rules_are_fixed(self):
        self.assertEqual(STOCK_SEATS, {10_000: 5, 100_000: 10, 1_000_000: 20})
        self.assertAlmostEqual(ETF_FRACTION + STOCK_FRACTION, 1.0)
        self.assertEqual(tuple(SCENARIOS), ("base", "double_cost", "one_day_delay"))

    def test_star_market_lot_is_preserved_by_buy_reservation(self):
        self.assertEqual(min_shares("688001.SH"), 200)
        quantity, _, _ = reserve_buy("20260105", "688001.SH", 700, 10.0, 11.0, 10_000, 1)
        self.assertEqual(quantity % 200, 0)


if __name__ == "__main__":
    unittest.main()
