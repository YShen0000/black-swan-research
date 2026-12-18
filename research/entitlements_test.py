import unittest
from types import SimpleNamespace

import pandas as pd

from .cn61 import held_action_gaps
from .cn65 import ISSUES
from .cn66 import available, payments
from .execution import simulate
from .run import POSITION_FIELDS


class RightsTest(unittest.TestCase):
    def setUp(self):
        self.issue = ISSUES[1]
        self.days = ['20220330', '20220331', '20220401', '20220406', '20220407', '20220408', '20220411', '20220412']
        self.bars = {day: {} for day in self.days}
        self.bars[self.days[0]][self.issue.symbol] = SimpleNamespace(close=8.48, suspended=False)
        self.action = SimpleNamespace(close=8., suspended=False, split=0., dividend=0., adj_factor=1.0476)
        self.bars[self.days[-1]][self.issue.symbol] = self.action
        self.flags = {day: set() for day in self.days}

    def test_lapse_retains_price_loss_without_cash_or_stock_credit(self):
        issue = self.issue
        account = {issue.symbol: 100}
        with self.assertRaisesRegex(ValueError, 'Unverified stock entitlement'):
            simulate(1000, {}, self.days, self.bars, self.flags, initial_holdings=account)
        known = {(issue.ex_day, issue.symbol): issue.validate(self.bars, self.days)}
        book = []
        daily, orders, _, gaps = simulate(1000, {}, self.days, self.bars, self.flags, initial_holdings=account,
                                          position_log=book, lapsed_rights=known)
        self.assertFalse(gaps)
        self.assertTrue(daily.cash.eq(1000).all())
        self.assertAlmostEqual(daily.wealth.iloc[-1] - daily.wealth.iloc[0], -48.)
        holdings = pd.DataFrame(book, columns=POSITION_FIELDS)
        self.assertEqual(issue.account(holdings, orders, self.days)['601108_ex_close_qty'], 100)
        holdings.loc[holdings.day == issue.ex_day, 'qty'] += 30
        with self.assertRaisesRegex(ValueError, 'Unexpected rights credit'):
            issue.account(holdings, orders, self.days)
        self.action.split = .3
        with self.assertRaisesRegex(ValueError, 'Rights event mismatch'):
            simulate(1000, {}, self.days, self.bars, self.flags, initial_holdings=account, lapsed_rights=known)

    def test_suspended_exit_is_not_a_disposal(self):
        issue = self.issue
        panel = pd.DataFrame([dict(day=day, symbol=issue.symbol, split=0., dividend=0., st=False,
                                   suspended=False, close=price, adj_factor=factor)
                              for day, price, factor in [(issue.record, 8.48, 1.), (issue.ex_day, 8., 1.0476)]])
        plans = {'test': {'20220228': {issue.symbol: 1.}, '20220331': {}}}
        gaps = held_action_gaps(panel.set_index(['day', 'symbol']), {'calendar': self.days}, plans, ISSUES)
        self.assertEqual(gaps.signal.tolist(), ['20220228'])
        self.bars[self.days[1]][issue.symbol] = self.action
        with self.assertRaisesRegex(ValueError, 'during rights suspension'):
            issue.validate(self.bars, self.days)


class DistributionTest(unittest.TestCase):
    def test_no_early_release_or_double_count(self):
        held = [dict(symbol='511010.SH', day='20260918', qty=1000, amount=620.)]
        events = {('511010.SH', '20260918'): dict(pay_day='20260923', per_share=.6204)}
        self.assertEqual(available('20260918', 100., 0., held, events), 100.)
        self.assertEqual(available('20260923', 720., 620., held, events), 100.)
        self.assertAlmostEqual(available('20260924', 720., 620., held, events), 720.40)
        with self.assertRaisesRegex(ValueError, 'does not reconcile'):
            available('20260924', 720., 0., held, events)

    def test_reject_unmatched_notice(self):
        with self.assertRaisesRegex(ValueError, 'identity or dates'):
            payments([], [])
