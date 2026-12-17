import unittest

import pandas as pd

from . import pool_rank as rank
from .pool_risk_test import quote


class RankTest(unittest.TestCase):
    def test_ranking_is_adjusted_and_uses_only_the_trailing_window(self):
        bars = {day: {'split': quote(10+day/100 if day < 100 else (10+day/100)/2, 2 if day == 100 else 1),
                      'flat': quote(10), 'leader': quote(10+day/50)} for day in range(201)}
        bars[200]['flat'] = quote(100)
        saved = pd.DataFrame(dict(day=199, symbol=['split','flat','leader'], eligible=True, reset=False))
        base = {199: {'leader': .3, 'split': .3}}
        ranked, _ = rank.choices(base, saved, bars)
        self.assertEqual(list(ranked[199]), ['leader', 'split'])
        self.assertAlmostEqual(ranked[199]['split'], 11.99/10.79-1)
        bars[50].pop('flat')
        with self.assertRaisesRegex(ValueError, 'window'):
            rank.choices(base, saved, bars)

    def test_attribution_and_exhaustive_pair_counts(self):
        gains = {'510300.SH': .3, '510500.SH': .1, '518880.SH': .05, '511010.SH': -.05}
        result = rank.opportunity(gains, {'510300.SH': .25, '518880.SH': .25})
        self.assertAlmostEqual(result['equal'], .05)
        self.assertAlmostEqual(result['allocation'], 0.)
        self.assertAlmostEqual(result['selection'], .0375)
        self.assertEqual([result[key] for key in ('pairs','wins','losses','ties')], [6,4,1,1])
        stocks = rank.opportunity(gains, {'510300.SH': .25, '510500.SH': .25})
        self.assertAlmostEqual(stocks['allocation'], .05)
        self.assertAlmostEqual(stocks['selection'], 0.)
        self.assertEqual(rank.opportunity({}, {})['difference'], 0.)
        self.assertEqual(rank.opportunity({'510300.SH': .1}, {'510300.SH': .5})['difference'], 0.)

    def test_all_draws_keep_budgets_and_non_decisions(self):
        base = {'01': {'a': .25, 'b': .25}, '02': {'a': .3}}
        ranked = {'01': {'a': .3, 'b': .2, 'c': .1}, '02': {'a': .3}}
        diagnostics = pd.DataFrame([dict(signal=day, symbol=symbol, eligible=True, momentum=value)
                                    for day, group in ranked.items() for symbol, value in group.items()])
        plans = dict(rank.sector.rank_plans(base, diagnostics))
        self.assertEqual(len(plans), 202)
        for plan in plans.values():
            rank.validate_plan(base, ranked, plan)
        self.assertEqual(plans['P']['01'], {'c': .25, 'b': .25})
        for change in [{'a': .2}, {'d': .3}]:
            with self.assertRaises(ValueError):
                rank.validate_plan(base, ranked, {**base, '02': change})

    def test_non_choices_and_partial_month_do_not_inflate_opportunity_count(self):
        dates = pd.date_range('2018-01-31', '2026-11-30', freq='ME').strftime('%Y%m%d').tolist()+['20261215']
        rows = pd.DataFrame(dict(until=dates, count=3, difference=.03, allocation=.01, selection=.02))
        rows.loc[0,'count'] = 2
        rows.loc[107,'difference'] = 100.
        result = rank.summarize(rows)
        self.assertEqual(result['full']['months'], 106)
        self.assertEqual(result['ex2020']['months'], 94)
        self.assertAlmostEqual(result['full']['difference'], .03)

    def test_gate_keeps_failures_from_each_layer(self):
        base = {'full': dict(exposure=.5, cagr=.06, dd=.1), **{name: {'total': .1} for name in rank.pool.CRISES}}
        alternative = {'full': dict(exposure=.47, cagr=.04, dd=.1), **{name: {'total': 0.} for name in rank.pool.CRISES}}
        accounts = {key: dict(J=base, E=alternative, P=alternative) for key in rank.pool.SCENARIOS}
        failed = rank.check({'early': {'difference': 0.}}, {'failed': ['rank']}, accounts)
        self.assertIn('theory:early', failed)
        self.assertIn('CN08:rank', failed)
        self.assertIn('delay:P:exposure', failed)
        self.assertNotIn('base:E:crises', failed)
