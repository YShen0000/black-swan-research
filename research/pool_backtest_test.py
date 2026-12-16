import unittest

import numpy as np
import pandas as pd

from .etf_pools import POOLS
from .freeze import ETFS
from .pool_backtest import KEYS, overlay, states
from .pool_clock import decision, differences
from .state_rules import exposures


class PoolBacktestTest(unittest.TestCase):
    def test_pool_keys_and_sizes_are_fixed(self):
        self.assertEqual(KEYS, ("P0", "P1", "P3"))
        self.assertEqual(len(POOLS[10_000]), 4)
        self.assertEqual(len(POOLS[100_000]), 5)

    def test_actual_equity_excludes_gold_bonds_and_cash(self):
        daily = pd.DataFrame({'wealth': [100, 100], 'cash': [100, 40]}, index=['first', 'next'])
        holdings = pd.DataFrame({'day': ['next'] * 3, 'symbol': ['510300.SH', '518880.SH', '511010.SH'],
                                 'value': [10, 20, 30]})
        self.assertEqual(exposures(daily, holdings), dict(stock_exposure=.1, gold_exposure=.2,
                                                         bond_exposure=.3, cash_exposure=.4))
        holdings.loc[0, 'symbol'] = 'unknown'
        with self.assertRaises(ValueError):
            exposures(daily, holdings)

    def test_clock_uses_only_available_turnover_and_prices(self):
        days = pd.bdate_range('2019-01-01', '2020-01-31').strftime('%Y%m%d')
        columns = pd.MultiIndex.from_product([['close', 'adj_factor', 'turnover'], ETFS])
        frame = pd.DataFrame(1., index=days, columns=columns)
        frame['turnover'] = 1e8
        frame[('close', '511010.SH')] = 120.
        day = '20191231'
        rows, state, weights = decision(frame, day, 10000)
        self.assertFalse(next(row['asof'] for row in rows if row['symbol'] == '511010.SH'))
        self.assertTrue(state['below_market'])
        frame.loc['20200101':] = np.nan
        self.assertEqual(decision(frame, day, 10000), (rows, state, weights))
        frame.loc[day, ('turnover', '510880.SH')] = np.nan
        changed, _, _ = decision(frame, day, 10000)
        self.assertEqual(next(row['reasons'] for row in changed if row['symbol'] == '510880.SH'), 'turnover')
        self.assertEqual(differences(pd.DataFrame(rows)), {'10000': 1})
        self.assertEqual(differences(pd.DataFrame(rows).assign(asof=lambda table: table.fixed)), {'10000': 0})

    def test_no_midmonth_lookahead_or_stale_month_end(self):
        days = pd.bdate_range('2019-01-01', '2019-12-31').strftime('%Y%m%d')
        symbols = ('510300.SH',)
        index = pd.MultiIndex.from_product([days, symbols], names=['day', 'symbol'])
        panel = pd.DataFrame(1., index=index, columns=['close', 'adj_factor'])
        with self.assertRaises(ValueError):
            states(panel, days, ['20191230'], symbols)
        panel.loc[('20191231', '510300.SH'), 'close'] = np.nan
        with self.assertRaises(ValueError):
            states(panel, days, ['20191231'], symbols)

    def test_rejected_month_resets_confirmation(self):
        weights = {'510300.SH': .5, '518880.SH': .5}
        plan = dict.fromkeys(['jan', 'feb', 'mar', 'apr'], weights)
        signal = dict.fromkeys(plan, {'below_market': True, 'c1': False})
        result = overlay(plan, signal, 'P3', {'feb'}, ETFS)
        self.assertEqual(result, {'jan': weights, 'feb': {}, 'mar': weights, 'apr': {'518880.SH': .5}})


if __name__ == "__main__":
    unittest.main()
