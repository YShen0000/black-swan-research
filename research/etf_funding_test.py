import unittest

import pandas as pd

from . import etf_funding as funding


class FundingTest(unittest.TestCase):
    def setUp(self):
        self.days = ['20260108','20260109','20260112','20260113','20260114']
        self.daily = pd.DataFrame(dict(cash=[100.,120.,130.,21.,21.], opening_cash=[100.,100.,120.,130.,21.],
                                       buy_cost=[0.,0.,0.,109.,0.], dividends=[0.,20.,10.,0.,0.]), index=self.days)
        self.orders = pd.DataFrame(dict(signal=[self.days[2]]*2, day=[self.days[3]]*2, buy_reserved=[60.,55.]))
        self.held = [dict(day=self.days[1], symbol='AAA', amount=20.), dict(day=self.days[2], symbol='BBB', amount=10.)]

    def test_cash_and_reservations_are_distinct(self):
        result, detail = funding.stress(self.daily, self.orders, self.held, 100.)
        self.assertEqual(result['safe_lag'], 2)
        self.assertEqual(result['lags']['3']['max_gap'], 15.)
        self.assertEqual(result['lags']['3']['max_spent_gap'], 9.)
        self.assertEqual(result['lags']['3']['withheld'], self.held)
        self.assertEqual(detail.iloc[0].pending_1, 0.)
        self.assertEqual(detail.iloc[0].pending_3, 30.)
        self.orders.buy_reserved = [80., 55.]
        with self.assertRaises(ValueError):
            funding.stress(self.daily, self.orders, self.held, 100.)

    def test_exact_lag_is_available_and_current_event_excluded(self):
        held = [dict(day=self.days[0], amount=20.), dict(day=self.days[3], amount=30.)]
        result, _ = funding.stress(self.daily, self.orders, held, 100.)
        self.assertEqual(result['safe_lag'], 3)
        self.assertEqual(result['lags']['3']['days'], 0)
        self.assertEqual(result['lags']['5']['days'], 1)
        self.assertEqual(result['lags']['5']['spent_days'], 0)
        result, _ = funding.stress(self.daily, self.orders, [], 100.)
        self.assertIsNone(result['safe_lag'])

    def test_prior_holdings_not_ex_day_purchases(self):
        book = pd.DataFrame([(self.days[0],'AAA',100), (self.days[1],'BBB',100)], columns=['day','symbol','qty'])
        events = [dict(day=self.days[1], symbol='AAA', inferred=.2), dict(day=self.days[1], symbol='BBB', inferred=.3),
                  dict(day=self.days[2], symbol='BBB', inferred=.1)]
        held = funding.entitlements(self.daily,book,events)
        self.assertEqual([item['amount'] for item in held], [20., 10.])
        with self.assertRaises(ValueError):
            funding.entitlements(self.daily,book,events[:2])

    def test_split_and_missing_reference(self):
        panel = pd.DataFrame(dict(close=[10.,5.,4.9], adj_factor=[1.,2.,5/4.9], dividend=[0.,0.,.1], split=[0.,1.,0.]),
                             index=pd.MultiIndex.from_product([self.days[:3],['AAA']],names=['day','symbol']))
        events = funding.action_list(panel, panel.close.iloc[:2])
        self.assertEqual([row['status'] for row in events], ['consistent','missing'])
        self.assertEqual(events[0]['inferred'],0.)
        with self.assertRaises(ValueError):
            funding.action_list(panel,pd.concat([panel.close, panel.close]))
