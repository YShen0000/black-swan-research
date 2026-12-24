import unittest

import pandas as pd

from . import attribution


class AttributionTest(unittest.TestCase):
    def test_daily_contribution_uses_previous_day_exposure(self):
        days = ['20200102', '20200103', '20200106']
        account = {
            'start': days[0],
            'nav': [1., 1.10, 1.10],
            'cagr': .1,
            'dd': 0.,
            'exposure_series': {
                'stock': [1., 1., 0.], 'bond': [0., 0., 0.],
                'gold': [0., 0., 0.], 'cash': [0., 0., 1.],
            },
        }
        prices = pd.DataFrame({
            '510300.SH': [100., 110., 110.],
            '511010.SH': [100., 100., 100.],
            '518880.SH': [100., 100., 100.],
        }, index=days)

        result = attribution.attribute_account('CN76:EQ50', account, days, prices, 10_000)
        rows = result['daily']
        self.assertEqual(rows[1]['previous_day'], '20200102')
        self.assertAlmostEqual(rows[1]['stock_contribution'], .10)
        self.assertAlmostEqual(rows[2]['stock_contribution'], 0.)
        self.assertAlmostEqual(rows[1]['actual_return'], .10)
        self.assertAlmostEqual(rows[2]['actual_return'], 0.)
        self.assertAlmostEqual(result['summary']['cumulative_contribution']['stock'], .10)

    def test_trade_day_open_to_close_is_residual_not_lookahead(self):
        days = ['20200102', '20200103']
        account = {
            'start': days[0], 'nav': [1., 1.05], 'cagr': 0., 'dd': 0.,
            'exposure_series': {
                'stock': [0., 1.], 'bond': [0., 0.],
                'gold': [0., 0.], 'cash': [1., 0.],
            },
        }
        prices = pd.DataFrame({
            '510300.SH': [100., 110.], '511010.SH': [100., 100.], '518880.SH': [100., 100.],
        }, index=days)

        rows = attribution.attribute_account('CN76:EQ50', account, days, prices, 10_000)['daily']
        self.assertAlmostEqual(rows[1]['stock_contribution'], 0.)
        self.assertAlmostEqual(rows[1]['execution_and_cost_contribution'], .05)

