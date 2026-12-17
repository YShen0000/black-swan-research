import unittest
from types import SimpleNamespace

import numpy as np
import pandas as pd

from . import pool_risk as risk


def quote(price, factor=1., dividend=0., split=0.):
    return SimpleNamespace(close=price, adj_factor=factor, dividend=dividend, split=split, suspended=False)


class PoolRiskTest(unittest.TestCase):
    def test_trailing_window_and_sizing_guard(self):
        bars = {day: {'fund': quote(100 + 4*(day % 2))} for day in range(61)}
        dates = list(bars)
        bars[61] = {'fund': quote(float('nan'))}
        nominal = np.std([.02, -2/104]*30, ddof=1)*np.sqrt(242)
        raw, scaled = risk.forecast(dates, bars, {'fund': .05/nominal})
        self.assertAlmostEqual(nominal, raw)
        self.assertAlmostEqual(scaled, .1)
        with self.assertRaisesRegex(ValueError, 'budget'):
            risk.forecast(dates, bars, {'fund': .5})
        with self.assertRaisesRegex(ValueError, 'history'):
            risk.forecast(dates[1:], bars, {'fund': .5})
        bars[0] = {}
        with self.assertRaisesRegex(ValueError, 'observation'):
            risk.forecast(dates, bars, {'fund': .5})

    def test_constant_weight_versus_drifting_shares_and_cash(self):
        bars = {'start': {'fund': quote(10)}, 'split': {'fund': quote(5, 2, split=1)},
                'income': {'fund': quote(4, 1.25, dividend=1)}, 'end': {'fund': quote(5)}}
        path = risk.theoretical(list(bars), bars, {'fund': .5})
        np.testing.assert_allclose(path.constant, [0, 0, .125])
        np.testing.assert_allclose(path.holding, [0, 0, .1])
        self.assertTrue(risk.theoretical(list(bars), bars, {}).eq(0).all().all())

    def test_halt_requires_known_symbol_and_date(self):
        symbol = risk.pool.HALTED_ETF
        bars = {'20210205': {symbol: quote(10)}, risk.pool.HALT_DAY: {}, risk.pool.RESUME_DAY: {symbol: quote(9)}}
        path = risk.theoretical(list(bars), bars, {symbol: .5})
        np.testing.assert_allclose(path.holding, [0., -.05])
        bars[risk.pool.RESUME_DAY] = {}
        with self.assertRaisesRegex(ValueError, 'observation'):
            risk.theoretical(list(bars), bars, {symbol: .5})

    def test_partial_month_exclusion_and_distinct_breaches(self):
        index = pd.date_range('2018-01-31', '2026-11-30', freq='ME').strftime('%Y%m%d').tolist()+['20261215']
        rows = pd.DataFrame(0., index=index, columns=[*risk.STAGES, *risk.ERRORS, 'target', 'nominal'])
        rows.loc[index[:3], 'constant'] = [.1, .12, .11]
        rows.loc[index[:3], 'account'] = [.15, .08, .21]
        rows.loc[index[-1], 'account'] = .9
        summary = risk.sections(rows)
        self.assertEqual(summary['full']['months'], 107)
        self.assertEqual(summary['full']['worst'], index[2])
        self.assertEqual(summary['partial']['worst'], index[-1])
        self.assertEqual(summary['ex2020']['months'], 95)
        self.assertEqual(summary['active'], {'months': 0})
        for field in ('both', 'account_only', 'constant_only', 'over20'):
            self.assertEqual(summary['full'][field], 1)
        with self.assertRaisesRegex(ValueError, '107'):
            risk.sections(rows.iloc[1:])

    def test_driver_requires_every_slice_and_rejects_ties(self):
        sections = {key: {'absolute': dict(estimation=.03, drift=.01, implementation=.02)}
                    for key in ('early', 'late', 'full', 'ex2020', 'active')}
        self.assertEqual(risk.driver([{'sections': sections}]), 'estimation')
        sections['ex2020']['absolute']['implementation'] = .03
        self.assertEqual(risk.driver([{'sections': sections}]), 'mixed')
