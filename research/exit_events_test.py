import unittest

import numpy as np
import pandas as pd

from .exit_events import Account, attribute, daily_flows, episodes, log_parts, windows


class ExitEventTest(unittest.TestCase):
    def test_no_equity_month_does_not_split_episode_and_reset_breaks_it(self):
        signals = pd.DataFrame(dict(reset=[False]*4 + [True, False, False], above=[False]*7,
                                    removed=[0, .4, 0, .3, 0, 0, 0]), index=list('ABCDEFG'))
        self.assertEqual(episodes(signals), [(['B', 'C', 'D'], 'E'), (['G'], None)])
        signals.loc['F', 'removed'] = .5
        with self.assertRaisesRegex(ValueError, 'outside'):
            episodes(signals)

    def test_windows_exclude_signal_return_and_include_release_return(self):
        index = pd.Index(list('ABCDEFGHIJK'))
        phase = windows(index, [(['B'], 'D'), (['I'], None)])
        self.assertEqual(list(phase), ['other']*2 + ['exit']*2 + ['recovery']*3 + ['other']*2 + ['exit']*2)
        base = pd.Series(100., index=index)
        actual = pd.Series([100, 110, 110, 120, 100, 100, 100, 100, 100, 100, 105], index=index)
        parts = log_parts(actual, base, phase)
        self.assertAlmostEqual(parts['other'], np.log(1.1))
        self.assertAlmostEqual(parts['recovery'], np.log(100/120))
        self.assertAlmostEqual(sum(parts.values()), np.log(1.05))

    def test_fills_dividends_and_rejected_orders(self):
        daily = pd.DataFrame(dict(wealth=[1000., 1005., 1020.], dividends=[0., 0., 10.]), index=list('ABC'))
        orders = pd.DataFrame(dict(day=list('BBC'), symbol=['510300.SH', '518880.SH', '510300.SH'],
                                   qty=[100, 0, -100], price=[1., 2., 1.3], cost=[5., 0., 15.]))
        holdings = pd.DataFrame(dict(day=['B'], symbol=['510300.SH'], qty=[100], value=[110.]))
        dividends = pd.DataFrame({'510300.SH': [0., 0., .1]}, index=daily.index)
        flows = daily_flows(daily, orders, holdings, dividends)
        self.assertEqual(flows.stock.tolist(), [0., 10., 30.])
        self.assertEqual(flows.net.tolist(), [0., 5., 15.])
        self.assertEqual(flows.buy_fee.sum(), 5.)
        daily.at['C', 'dividends'] = 0.
        with self.assertRaisesRegex(ValueError, 'P&L'):
            daily_flows(daily, orders, holdings, dividends)

    def test_withdrawal_reconciles_and_cannot_mutate_prior_account(self):
        index = pd.Index(list('ABCDEFGHI'))
        flows = pd.DataFrame(0., index=index, columns=['stock', 'defensive', 'fees', 'net', 'bought', 'sold', 'held', 'buy_fee'])
        orders = pd.DataFrame(columns=['day'])
        def account(frame):
            daily = pd.DataFrame({'wealth': 100 + frame.net.cumsum()})
            return Account(daily, orders, orders, frame, 0., 0.)
        actual = account(flows.copy())
        flows['stock'] = [0, -2, -1, 4, 0, 1, 0, 0, -5]
        flows.loc['B', 'fees'] = 1.
        flows['net'] = flows.stock - flows.fees
        other = account(flows)
        removed = pd.Series([.2, .4], index=['A', 'C'])
        event, _ = attribute(actual, other, ['A', 'C'], 'E', removed)
        self.assertEqual((event['avoided'], event['missed'], event['net']), (3., 4., 0.))
        self.assertEqual((event['recovery_net'], event['later'], event['terminal']), (-1., 5., 4.))
        self.assertIsNone(event['actual_entry']['first'])
        other.daily.loc['A', 'wealth'] += 1
        with self.assertRaises(AssertionError):
            attribute(actual, other, ['A', 'C'], 'E', removed)
