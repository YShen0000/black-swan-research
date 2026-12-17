import unittest

import pandas as pd

from . import pool_rank, rank_pairs


class RankPairsTest(unittest.TestCase):
    def test_selection_identity(self):
        for symbols in [('510300.SH','510500.SH','159915.SZ','518880.SH'),
                        ('518880.SH','510300.SH','511010.SH','510500.SH','159915.SZ')]:
            gains = dict(zip(symbols, [.01, -.02, .05, .03, .01]))
            pairs = list(rank_pairs.comparisons(list(symbols[:2]), gains, .6))
            selection = pool_rank.opportunity(gains, dict.fromkeys(symbols[:2], .3))['selection']
            self.assertAlmostEqual(sum(pair['contribution'] for pair in pairs), selection)
            self.assertTrue(all(pair['other'] not in symbols[:2] for pair in pairs))

    def test_no_alternative(self):
        for symbols in [[], ['510300.SH'], ['510300.SH','518880.SH']]:
            self.assertEqual(list(rank_pairs.comparisons(symbols, dict.fromkeys(symbols, .03), .5)), [])

    def test_delete_keeps_original_denominator(self):
        pairs = pd.DataFrame([('20200131','510300.SH','510500.SH',.02), ('20220429','159915.SZ','510500.SH',.04)],
                             columns=['until','chosen','other','contribution'])
        result = rank_pairs.summarize(pairs, 'equity', 4)
        self.assertEqual(result['checks']['510300.SH'], dict(months=1, mean=.02))
        self.assertIsNone(result['checks']['510500.SH']['mean'])
        self.assertEqual(result['checks']['omit2020']['mean'], .04)
        self.assertEqual(result['contribution'], .015)
        self.assertIn('full:coverage', result['failed'])
        empty = rank_pairs.summarize(pairs.iloc[:0], 'defense', 4)
        self.assertIsNone(empty['median'])
        self.assertIn('median', empty['failed'])
