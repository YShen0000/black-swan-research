import unittest

import pandas as pd

from .exit_capital import decompose, verify_eligibility


class ExitCapitalTest(unittest.TestCase):
    def test_both_pool_switches_must_flip_sign(self):
        matrix = {(10000, 10000): -3, (10000, 100000): -1,
                  (100000, 10000): 1, (100000, 100000): 5}
        parts = decompose(matrix, 100000)
        self.assertEqual((parts['selection'], parts['execution'], parts['difference']), (5, 3, 8))
        self.assertTrue(parts['explains'])
        matrix[10000, 100000] = 0
        self.assertFalse(decompose(matrix, 100000)['explains'])

    def test_lot_threshold_cannot_excuse_other_pool_differences(self):
        small = pd.DataFrame([dict(day='20230928', symbol='511010.SH', coverage=1., turnover_p10=1e9,
                                   above=False, reset=False, lot_cost=12000., eligible=False, reasons='lot')])
        large = small.assign(eligible=True, reasons='')
        self.assertEqual(len(verify_eligibility(small, large, 100000)), 1)
        with self.assertRaises(ValueError):
            verify_eligibility(small.assign(reasons='turnover;lot'), large, 100000)
        with self.assertRaises(ValueError):
            verify_eligibility(small.assign(lot_cost=5000.), large.assign(lot_cost=5000.), 100000)
