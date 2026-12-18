import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

import pandas as pd

from .execution_coverage import key_coverage
from .limit_gaps import inventory
from .cn67 import reconcile
from .stock_universe import inactive_codes, universe


class ExecutionCoverageTest(unittest.TestCase):
    def test_code_change_filters_before_ranking_and_blocks_stale_pool(self):
        self.assertNotIn('601313.SH', inactive_codes('20180221'))
        self.assertIn('601313.SH', inactive_codes('20180228'))
        codes = ['601313.SH', '601360.SH'] + [f'000{number:03d}.SZ' for number in range(1, 80)]
        api = Mock()
        records = [dict(trade_code=code, turnover=100-rank, ts_millis=1514505600000)
                   for rank, code in enumerate(codes)]
        api.stock_candlesticks_daily.return_value = [{'data': {'total': len(codes), 'records': records}}]
        calendar = ['20171229', '20181228', '20191231']
        with TemporaryDirectory() as folder:
            root = Path(folder)
            flags = dict.fromkeys(calendar, set())
            universe(api, calendar[:2], flags, root)
            for row in records:
                row['ts_millis'] = 1545955200000
            pool = universe(api, calendar, flags, root)
            self.assertEqual(pool['2019']['stocks'], codes[1:])
            (root/'pool-20181228.json').write_text('{"asof":"20181228","stocks":["601313.SH"]}')
            with self.assertRaisesRegex(ValueError, 'identities'):
                universe(api, calendar, flags, root)

    def test_key_coverage_is_point_in_time(self):
        rows = pd.DataFrame({"day": ["20200102", "20200103"],
                             "symbol": ["000001.SZ", "000001.SZ"]})
        limits = pd.DataFrame({"day": ["20200102"], "symbol": ["000001.SZ"]})
        result = key_coverage(rows, limits)
        self.assertEqual(result["exact_rows"], 1)
        self.assertEqual(result["coverage"], .5)

    def test_supplement_counts_repeated_paths_but_exports_unique_days(self):
        orders = pd.DataFrame(dict(day=['20200102', '20200103', '20200103', '20200103'],
                                   symbol='000001.SZ', qty=[100, 100, 200, 0],
                                   status=['filled', 'filled', 'partial', 'limit']))
        panel = orders.drop_duplicates('day').set_index(['day', 'symbol'])
        limits = orders.iloc[:1].assign(down_limit=9., pre_close=10., up_limit=11.)
        report, gaps = inventory(panel, orders, limits)
        self.assertEqual(report['traded']['exact_rows'], 1)
        self.assertEqual(report['traded']['rows'], 3)
        self.assertEqual(gaps[['day', 'fills', 'limit_rejects']].values.tolist(), [['20200103', 2, 1]])
        for invalid in [pd.concat([limits, limits]), limits.assign(up_limit=float('nan'))]:
            with self.assertRaises(ValueError):
                inventory(panel, orders, invalid)

    def test_exact_bounds_depend_on_direction_and_never_replace_missing_prices(self):
        orders = pd.DataFrame(dict(day='20200102', symbol=['000001.SZ'] * 4 + ['000002.SZ', '000003.SZ'],
                                   requested=[100, -100, -100, 100, 100, 100], qty=[0, -100, 0, 100, 0, 0],
                                   price=11., status=['limit', 'filled', 'limit', 'filled', 'limit', 'limit'],
                                   capital=10000))
        panel = orders.drop_duplicates('symbol').set_index(['day', 'symbol']).assign(open=11.)
        limits = panel.reset_index()[['day', 'symbol']].iloc[:2].assign(pre_close=10., down_limit=9., up_limit=[11., 0.])
        report, rows = reconcile(panel, orders, limits)
        self.assertEqual(rows.check.tolist(), ['matched', 'matched', 'wrong_side', 'wrong_side', 'invalid', 'missing'])
        self.assertEqual(report['accounts']['10000']['rejects']['exact'], 2)
        self.assertEqual(report['accounts']['all']['fills']['days'], 1)
        with self.assertRaises(ValueError):
            reconcile(panel, orders, pd.concat([limits, limits]))
        with self.assertRaises(ValueError):
            reconcile(panel, orders.assign(price=10.), limits)


if __name__ == "__main__":
    unittest.main()
