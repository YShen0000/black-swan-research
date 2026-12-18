import unittest

import pandas as pd

from .execution_coverage import key_coverage
from .limit_gaps import inventory


class ExecutionCoverageTest(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
