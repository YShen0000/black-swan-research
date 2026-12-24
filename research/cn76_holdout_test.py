import unittest

import pandas as pd

from . import cn76_holdout


class CN76HoldoutTest(unittest.TestCase):
    def test_period_uses_only_the_requested_curve_slice(self):
        account = {"start": "20200101", "nav": [1.0, 0.9, 1.08, 1.2]}
        days = ["20200101", "20230101", "20230102", "20230103"]
        cagr, dd, terminal = cn76_holdout._period(account, days, "20230101")
        self.assertAlmostEqual(terminal, 1.2 / 0.9)
        self.assertLess(dd, 0.0 + 1e-12)
        self.assertGreater(cagr, 0.0)

    def test_holdout_contract_is_fixed(self):
        self.assertEqual(cn76_holdout.HOLDOUT_START, "20230101")
        self.assertEqual(cn76_holdout.COVID, ("20200219", "20200630"))
        self.assertEqual(len(cn76_holdout.KEYS), 5)
