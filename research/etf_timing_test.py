import unittest

import pandas as pd

from . import etf_timing, pool_backtest as pool, pool_clock
from .freeze import ETFS


class TimingTest(unittest.TestCase):
    def test_halt_is_not_a_price_or_a_permanent_data_failure(self):
        days = pd.bdate_range('2020-01-01', '2022-02-01').strftime('%Y%m%d')
        columns = pd.MultiIndex.from_product([['close', 'adj_factor', 'turnover'], ETFS])
        frame = pd.DataFrame(1., index=days, columns=columns)
        frame['turnover'] = 2e8
        frame.loc[pool.HALT_DAY, ('close', pool.HALTED_ETF)] = float('nan')

        def row(day, corrected):
            rows = pool_clock.eligible(frame.loc[:day], 10000, account_for_halt=corrected)
            return next(item for item in rows if item['symbol'] == pool.HALTED_ETF)

        self.assertLess(row(pool.HALT_DAY, True)['coverage'], 1.)
        self.assertEqual(row(pool.RESUME_DAY, True)['reasons'], 'window')
        self.assertTrue(row(days[-1], True)['asof'])
        self.assertEqual(row(days[-1], False)['reasons'], 'coverage')
        frame.loc['20210210', ('close', pool.HALTED_ETF)] = float('nan')
        self.assertEqual(row(days[-1], True)['reasons'], 'coverage')
        frame.loc[pool.HALT_DAY, ('close', pool.HALTED_ETF)] = 1.
        with self.assertRaisesRegex(ValueError, 'Unexpected quote'):
            row(days[-1], True)

    def test_cannot_use_open_of_halt_or_resumption(self):
        holdings = pd.DataFrame(columns=['day', 'symbol', 'stale'])
        for day in (pool.HALT_DAY, pool.RESUME_DAY):
            orders = pd.DataFrame([{'day': day, 'symbol': pool.HALTED_ETF}])
            with self.assertRaisesRegex(ValueError, '09:30'):
                pool.check_halt(orders, holdings, {})
        stale = pd.DataFrame([{'day': pool.HALT_DAY, 'symbol': '510300.SH', 'stale': True}])
        with self.assertRaisesRegex(ValueError, 'Unexpected stale'):
            pool.check_halt(orders.iloc[:0], stale, {})

    def test_haircut_only_drops_equity(self):
        plan = {'159915.SZ': .4, '518880.SH': .3, '511010.SH': .2}
        result = etf_timing.haircut(plan)
        self.assertAlmostEqual(result['159915.SZ'], .3)
        self.assertEqual(result['518880.SH'], .3)
        self.assertEqual(result['511010.SH'], .2)
        self.assertEqual(plan['159915.SZ'], .4)
        self.assertEqual(etf_timing.haircut({}), {})

    def test_robustness_requires_matched_exposure_and_all_periods(self):
        rows = []
        for scenario in pool.SCENARIOS:
            for key, gain in [('P3', .06), ('S75', .05)]:
                rows.append(dict(clock='halt', capital=10000, scenario=scenario, key=key, cagr=gain,
                                 dd=.10, stock_exposure=.25, early_cagr=gain, late_cagr=gain,
                                 ex2020_cagr=gain, ex_bear_cagr=gain))
        self.assertEqual(etf_timing.compare(rows, 'S75')[0]['failed'], [])
        rows[0].update(ex_bear_cagr=.05, stock_exposure=.28)
        self.assertCountEqual(etf_timing.compare(rows, 'S75')[0]['failed'], ['base:exposure', 'ex_bear_cagr'])
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            etf_timing.compare(rows[:-1], 'S75')
