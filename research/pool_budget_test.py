import unittest
from types import SimpleNamespace

import pandas as pd

from . import pool_budget as budget


class BudgetTest(unittest.TestCase):
    def test_separate_histories_and_no_current_or_future_observations(self):
        base = {'01': {'a': .25}, '02': {}, '03': {'b': .4, 'c': .4},
                '04': {'c': .5}, '05': {'a': .1, 'b': .1}, '06': {'b': .2}}
        plans = budget.controls(base)
        self.assertEqual(plans['H'], {'01': {'a': .25}, '02': {}, '03': {'b': .4, 'c': .4},
                                      '04': {'c': .25}, '05': {'a': .4, 'b': .4}, '06': {'b': .375}})
        self.assertEqual(plans['R']['05'], {'a': .5, 'b': .5})
        for invalid in [{'02': {}, '01': {}}, {'01': {'a': .4, 'b': .3}}, {'01': {'a': .51}}]:
            with self.assertRaises(ValueError):
                budget.controls(invalid)

    def test_distribution_and_conversion(self):
        def bar(close, dividend, split):
            return {'fund': SimpleNamespace(close=close, dividend=dividend, split=split, suspended=False)}
        bars = {'01': bar(10, 8, 0), '02': bar(5, 1, 1), '03': bar(6, .5, 0)}
        self.assertAlmostEqual(budget.holding_return(bars, list(bars), 'fund'), .4)
        with self.assertRaises(ValueError):
            budget.holding_return(bars, ['01', 'missing', '03'], 'fund')

    def test_level_uses_only_selected_months_and_preserves_flat_month_residual(self):
        gaps = pd.DataFrame({'a': [.1, .3, None], 'b': [None, -.2, None]})
        gains = pd.DataFrame({'a': [-.1, .2, None], 'b': [None, .1, None]})
        net = pd.Series([-.01, .038, .005])
        parts = budget.decomposition(gaps, gains, net)
        self.assertAlmostEqual(parts.level.sum(), 0.)
        self.assertAlmostEqual(parts.timing.sum(), .03)
        self.assertAlmostEqual(parts.execution.iloc[1], -.002)
        self.assertAlmostEqual(parts.execution.iloc[2], .005)
        with self.assertRaises(ValueError):
            budget.decomposition(gaps, gains.fillna(0), net)

    def test_exclusions_recenter_each_remaining_product(self):
        table = pd.DataFrame({'P0': 0., 'H': 0., 'gap_a': [.1, .2, .3, .4], 'gain_a': [.1, .2, .3, .4],
                              'full_timing': [-.015, -.01, .015, .06]},
                             index=['20191231', '20200131', '20200228', '20200331'])
        result = budget.sensitivity(table)
        self.assertAlmostEqual(result['without_months']['2019'], .02)
        self.assertAlmostEqual(result['without_months']['top3'], 0.)
        self.assertEqual(result['without_product']['a'], 0.)
        table['full_timing'] = 0.
        with self.assertRaises(ValueError):
            budget.sensitivity(table)

    def test_subperiod_exposure_and_crisis_ties_block_acceptance(self):
        actual, control = {}, {}
        for name in ('full', 'early', 'late', 'ex2020', 'ex_bear', *budget.pool.CRISES):
            control[name] = dict(exposure=.5, stock=.4, cagr=.05, dd=.1, total=.01)
            actual[name] = dict(control[name], cagr=.06)
        pairs = dict.fromkeys(budget.pool.SCENARIOS, (actual, control))
        summary = dict.fromkeys(('full', 'early', 'late'), {'timing': .01})
        actual['early']['stock'] = .421
        self.assertEqual(budget.verdict(pairs, summary)['failed'], ['crises', 'exposure'])
        actual['early']['stock'] = .42
        for name in list(budget.pool.CRISES)[:3]:
            actual[name]['total'] = .02
        self.assertFalse(budget.verdict(pairs, summary)['failed'])
