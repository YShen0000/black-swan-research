import unittest
from unittest.mock import Mock, patch

import pandas as pd

from . import etf_universe_audit as funds, model


class EtfAuditTest(unittest.TestCase):
    def setUp(self):
        self.days = ['20241230', '20241231']
        self.api = Mock()
        self.symbols = ['510300.SH', '511260.SH']
        self.api.etf_description_all.return_value = dict(code=200, data=[
            dict(symbol=symbol, name='ETF', asset_class='bond', inception_date='2017-01-01',
                 tracking_index='index', supports_t0=False) for symbol in self.symbols])
        self.batch = [dict(symbol=symbol, total=2, items=[dict(ts_millis=funds.millis(day)+54_000_000,
                      open=100, close=100, low=99, high=101, turnover=1e9, volume=10000000)
                      for day in self.days]) for symbol in self.symbols]
        self.api.etf_candlesticks_batch.return_value = dict(code=200, data=self.batch)

    def run_audit(self):
        with patch.object(funds, 'CANDIDATES', {'bond_cash': self.symbols}), \
             patch.object(funds.lab, 'load', return_value=(self.days,)):
            return funds.audit(self.api, *self.days)

    def test_cutoff_includes_close_and_rejects_stale_price(self):
        self.batch[1]['items'].pop()
        self.batch[1]['total'] = 1
        table, _, quotes = self.run_audit()
        self.assertEqual(len(quotes), 3)
        self.assertTrue(pd.isna(table.iloc[1].buy_one_lot_cost))
        self.assertFalse(table.iloc[1].lot_reachable_50pct_10k)
        self.assertTrue(table.turnover_p10_60.isna().all())
        request = self.api.etf_candlesticks_batch.call_args.kwargs
        self.assertEqual(request['since_ts_millis'], int(pd.Timestamp('2024-12-29T16:00Z').timestamp()*1000))
        self.assertEqual(request['until_ts_millis'], int(pd.Timestamp('2024-12-31T16:00Z').timestamp()*1000)-1)

    def test_common_missing_day_is_not_full_coverage(self):
        for row in self.batch:
            row['items'].pop()
            row['total'] = 1
        with self.assertRaisesRegex(ValueError, 'frozen trading calendar'):
            self.run_audit()

    def test_share_only_code_does_not_silently_fetch_another_security(self):
        self.symbols.append('159002.SZ')
        self.api.etf_description_all.return_value['data'].append(dict(
            self.api.etf_description_all.return_value['data'][0], symbol='159002.SZ'))
        table, _, quotes = self.run_audit()
        self.assertEqual(self.api.etf_candlesticks_batch.call_args.kwargs['symbols'], self.symbols[:2])
        self.assertEqual(table.iloc[-1].shared_trading_code, '159001.SZ')
        self.assertEqual(table.iloc[-1].bars, 0)
        self.assertEqual(set(quotes.symbol), set(self.symbols[:2]))

    def test_partial_duplicate_and_outside_batches_stop(self):
        self.batch[1]['total'] = 3
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            self.run_audit()
        self.batch[1]['total'] = 2
        self.batch[1]['items'][0]['ts_millis'] = funds.millis('20250101')
        with self.assertRaisesRegex(ValueError, 'outside'):
            self.run_audit()
        self.batch[1]['items'][0]['ts_millis'] = funds.millis('20241231')
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            self.run_audit()
        self.batch.append(self.batch[0])
        with self.assertRaisesRegex(ValueError, 'symbols incomplete'):
            self.run_audit()

    def test_invalid_quote_and_future_cutoff_stop(self):
        self.batch[1]['items'][0]['high'] = 98
        with self.assertRaisesRegex(ValueError, 'Invalid ETF quote'):
            self.run_audit()
        with self.assertRaisesRegex(ValueError, 'completed date'):
            funds.trading_days('20180101', '20990101')

    def test_adjacent_annual_windows_retain_both_boundary_sessions(self):
        responses = []
        for day in ['20191231', '20200102']:
            item = dict(ts_millis=funds.millis(day)+54_000_000)
            responses.append(dict(code=200, data=[dict(symbol='510300.SH', total=1, items=[item])]))
        self.api.etf_candlesticks_batch.side_effect = responses
        result = funds.bars(self.api, ['510300.SH'], '20190101', '20200102')
        self.assertEqual(len(result['510300.SH']), 2)
        first, second = self.api.etf_candlesticks_batch.call_args_list
        self.assertEqual(first.kwargs['until_ts_millis'] + 1, second.kwargs['since_ts_millis'])

    def test_fee_applies_fund_terms_without_extending_execution_whitelist(self):
        self.assertNotIn('511260.SH', model.FUNDS)
        for price in (1., 136.95, 100.011, 400.):
            amount = price * 100
            self.assertEqual(funds.lot_cost(price), amount + model.fee('20261214', '511010.SH', amount, False, 1))
        for price in (float('nan'), float('inf'), 0, -1):
            with self.assertRaises(ValueError):
                funds.lot_cost(price)
