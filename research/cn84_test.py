import unittest

from .cn84 import blend_accounts


class CN84Test(unittest.TestCase):
    def test_equal_capital_blend(self):
        first = {'start': '20200101', 'nav': [1., 1.1], 'cash_nav': [1., 1.]}
        second = {'start': '20200101', 'nav': [1., .9], 'cash_nav': [1., 1.]}
        daily = blend_accounts(first, second, 10000)
        self.assertAlmostEqual(daily.wealth.iloc[0], 10000.)
        self.assertAlmostEqual(daily.wealth.iloc[1], 10000.)
        self.assertAlmostEqual(daily.cash.iloc[0], 10000.)

    def test_rejects_mismatched_starts(self):
        first = {'start': '20200101', 'nav': [1.], 'cash_nav': [1.]}
        second = {'start': '20200102', 'nav': [1.], 'cash_nav': [1.]}
        with self.assertRaises(ValueError):
            blend_accounts(first, second, 10000)
