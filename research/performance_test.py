import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import pandas as pd

from . import performance


class PerformanceTest(TestCase):
    def setUp(self):
        self.days = ['20200102', '20200103', '20200106', '20210104']
        self.daily = pd.DataFrame({'wealth': [100, 120, 90, 110], 'cash': [100, 60, 0, 110]}, index=self.days)

    def test_daily_path_includes_opening_cash_and_intermediate_loss(self):
        row = performance.account(self.days, 100, self.daily)
        self.assertEqual(row['nav'], [1, 1.2, .9, 1.1])
        self.assertAlmostEqual(row['dd'], .25)
        self.assertAlmostEqual(row['cagr'], 1.1**(365.25/368)-1)
        self.assertAlmostEqual(row['exposure'], .5)
        with self.assertRaises(ValueError):
            performance.account(self.days, 100, self.daily, [row['cagr'], .1, .5])

    def test_reject_gaps_wrong_principal_and_bad_marks(self):
        for daily in (self.daily.iloc[1:], self.daily.iloc[::-1], self.daily * 2,
                      self.daily.replace(90, float('nan')), self.daily.replace(60, -1)):
            with self.assertRaises(ValueError):
                performance.account(self.days, 100, daily)

    def test_reject_stale_corrupt_or_mislabelled_book(self):
        with TemporaryDirectory() as folder, mock.patch.object(performance, 'STORE', Path(folder)), \
                mock.patch.object(performance, 'sources', return_value={'asset': 'v1'}):
            path = Path(folder)/'10000-base.json'
            payload = dict(capital=10000, scenario='base', sources={'asset': 'v1'})
            for changes in ({}, {'capital': 100000}, {'scenario': 'stress'}, {'sources': {'asset': 'v2'}}):
                item = {**payload, **changes}
                path.write_text(json.dumps(dict(payload=item, sha256=performance.checksum(item))))
                if not changes:
                    self.assertEqual(performance.read(10000, 'base'), payload)
                    path.write_text(json.dumps(dict(payload=item, sha256='bad')))
                with self.assertRaises(ValueError):
                    performance.read(10000, 'base')
