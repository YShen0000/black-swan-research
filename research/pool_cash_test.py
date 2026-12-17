import unittest

import pandas as pd

from . import cash, pool_cash


class PoolCashTest(unittest.TestCase):
    def test_two_seat_decomposition_and_resets(self):
        self.assertEqual(pool_cash.split_target({'stock': .25}, {}, False), (.5, .25, .25))
        self.assertEqual(pool_cash.split_target({}, {}, False), (1., 0., 0.))
        self.assertEqual(pool_cash.split_target({}, {}, True), (0., 0., 0.))
        for base, target, reset in [({'stock': .5}, {}, True), ({}, {'other': .1}, False),
                                    ({'stock': .5}, {'stock': .6}, False)]:
            with self.assertRaises(ValueError):
                pool_cash.split_target(base, target, reset)

    def test_delayed_start_and_missing_are_not_policy_cash(self):
        bridge = pd.DataFrame(0., index=range(3), columns=cash.BUCKETS)
        bridge['signal'] = ['', 'first', 'second']
        bridge['anchor_nav'] = bridge['wealth'] = bridge['cash'] = 100.
        bridge['denominator_ratio'] = 0.
        bridge.at[0, 'initial'] = bridge.at[1, 'missing'] = bridge.at[2, 'policy'] = 100.
        plan = {'first': {}, 'second': {}}
        result = pool_cash.shares(bridge, plan, plan, {'first'})
        self.assertEqual(result['empty'].tolist(), [0., 0., 1.])
        bridge.at[2, 'policy'] = 0.
        with self.assertRaisesRegex(ValueError, 'Policy'):
            pool_cash.shares(bridge, plan, plan, {'first'})

    def test_signed_gap_and_equal_effects(self):
        base = dict.fromkeys((*pool_cash.POLICY, *pool_cash.LOTS, *pool_cash.OTHER, 'actual'), 0.)
        base['days'] = 1
        small = dict(base, actual=.1, empty=.1, rounding=.1, execution=-.1)
        self.assertEqual(pool_cash.gap(small, base)['leader'], 'mixed')
        small.update(rounding=.15, actual=.15)
        self.assertEqual(pool_cash.gap(small, base)['leader'], 'lots')
        small.update(actual=1.)
        with self.assertRaisesRegex(ValueError, 'gap'):
            pool_cash.gap(small, base)
