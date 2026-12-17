import unittest

import pandas as pd

from . import equity_rank, sector


class EquityRankTest(unittest.TestCase):
    def test_preserve_defense_and_equity_budget(self):
        base = {'first': {'518880.SH': .3, '510300.SH': .3}, 'second': {'511010.SH': .5}, 'third': {}}
        ranked = {'first': [*base['first'], '510500.SH', '159915.SZ'],
                  'second': ['511010.SH'], 'third': []}
        choices = equity_rank.opportunities(base, ranked)
        self.assertEqual(list(choices), ['first'])
        plans = dict(equity_rank.plans(base, choices))
        self.assertEqual(plans, dict(equity_rank.plans(base, choices)))
        self.assertEqual(len(plans), 201)
        for name, plan in plans.items():
            self.assertEqual(plan['first']['518880.SH'], .3)
            self.assertAlmostEqual(sum(plan['first'].values()), .6)
            self.assertEqual(len(plan['first']), 4 if name == 'E' else 2)
            self.assertEqual(plan['second'], base['second'])
            self.assertEqual(plan['third'], {})

    def test_rank_threshold_and_controls(self):
        rows = [dict(capital=10000, variant=name, cagr=score, dd=.1, early_cagr=score, late_cagr=score,
                     ex2020_cagr=score, fees=0, turnover=0) for name, score in [('J',.05),('E',.03),('P',.06)]]
        rows.extend(dict(rows[1], variant=f'random-{index}', cagr=.04 if index < 179 else .05) for index in range(199))
        self.assertIn('cagr', sector.rank_checks(pd.DataFrame(rows))[0]['failed'])
        self.assertEqual(sector.rank_checks(pd.DataFrame(rows), ('E',))[0]['failed'], ['rank'])
        rows[-1]['cagr'] = .04
        self.assertEqual(sector.rank_checks(pd.DataFrame(rows), ('E',))[0]['failed'], [])
