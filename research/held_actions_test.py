import unittest
from types import SimpleNamespace

import pandas as pd

from .held_actions import held_events
from .execution import simulate


class HeldEventTest(unittest.TestCase):
    def test_uncertain_entitlement_stops_before_crediting_shares(self):
        days = ['20211213', '20211214', '20211215']
        symbol = '600518.SH'
        flags = {day: set() for day in days}
        before = SimpleNamespace(close=4.58, suspended=False)
        action = SimpleNamespace(close=4.09, suspended=False, split=1.8, dividend=0., adj_factor=1.0651)
        bars = {days[0]: {symbol: before}, days[1]: {}, days[2]: {symbol: action}}
        for factor in (1.0651, 1., float('nan')):
            action.adj_factor = factor
            book = []
            with self.assertRaisesRegex(ValueError, '20211215 600518.SH'):
                simulate(10000, {}, days, bars, flags, initial_holdings={symbol: 4800}, position_log=book)
            self.assertEqual([row[2] for row in book], [4800, 4800])
        action.adj_factor = 1.0651
        _, _, positions, gaps = simulate(10000, {}, days, bars, flags, initial_holdings={symbol: 4800},
                                          replay_cn42=True)
        self.assertEqual(positions[0]['qty'], 13440)
        self.assertEqual(len(gaps), 1)

    def test_prior_close_not_prior_quote_or_same_day_buyer(self):
        calendar = ['20211213', '20211214', '20211215']
        events = pd.DataFrame([dict(day=calendar[2], symbol='600518.SH', prev_day=calendar[0])])
        positions = pd.DataFrame(dict(day=calendar, qty=[100, 200, 300], group=['sold', 'held', 'bought'],
                                      scenario='base', capital=10000, symbol='600518.SH'))
        matched = held_events(events, positions, calendar)
        self.assertEqual(matched.prior_qty.tolist(), [200])
        self.assertEqual(matched.group.tolist(), ['held'])
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            held_events(pd.concat([events, events]), positions, calendar)
        with self.assertRaisesRegex(ValueError, 'positions'):
            held_events(events, pd.concat([positions, positions]), calendar)
