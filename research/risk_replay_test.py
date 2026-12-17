import unittest

import pandas as pd

from . import risk_replay as replay
from .pool_risk_test import quote


class ReplayTest(unittest.TestCase):
    def test_recovery_from_high_volatility_restores_nominal_weight(self):
        bars = {day: {'fund': quote(100 + (day < 40)*1.7*(day % 2))} for day in range(61)}
        returns = replay.pool_risk.nominal_returns(list(bars), bars, ['fund'])
        original = .05 / replay.pool_risk.volatility(returns)
        self.assertLess(original, .5)
        self.assertEqual(replay.alternative({60: {'fund': original}}, bars)[60]['fund'], .5)
        self.assertEqual(replay.resize(bars, ()), {})

    def test_no_lookahead_or_leverage(self):
        bars = {day: {'fund': quote(100 + (day > 40)*4*(day % 2))} for day in range(61)}
        base = {60: {'fund': .25}}
        result = replay.alternative(base, bars)
        bars[61] = {'fund': quote(1000)}
        self.assertEqual(replay.alternative(base, bars), result)
        self.assertTrue(0 < result[60]['fund'] < .5)

    def test_final_partial_month_never_counts(self):
        result = replay.breaches(pd.Series([.1, .2, .3, .4]))
        self.assertEqual(result, dict(months=3, over10=2, over20=1, peak=.3, peak_signal=2))

    def test_full_drawdown_must_improve_and_base_includes_slices(self):
        baseline = {name: dict(dd=.15, cagr=.05, exposure=.6, stock=.3, total=0.)
                    for name in ('full', 'early', 'late', 'ex2020', 'ex_bear', *replay.pool.CRISES)}
        rules = dict(P0=baseline, M={key: dict(row) for key, row in baseline.items()})
        risks = dict.fromkeys(rules, dict(over10=20, peak=.2))
        self.assertEqual(replay.gate(rules, risks, 'base')['failed'], ['full:dd', 'crises'])
        self.assertEqual(replay.gate(rules, risks, 'stress')['failed'], ['full:dd'])
        rules['M']['full'].update(dd=.14, exposure=.63)
        self.assertEqual(replay.gate(rules, risks, 'delay')['failed'], ['exposure'])
