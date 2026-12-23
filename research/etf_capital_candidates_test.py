import unittest

import pandas as pd

from . import etf_capital_candidates as candidates


class EtfCapitalCandidatesTest(unittest.TestCase):
    def test_affordability_and_history_are_fixed_gates(self):
        meta = pd.DataFrame([
            {"symbol": "BOND", "name": "bond", "asset_class": "bond", "inception_date": "2020-01-01"},
            {"symbol": "SHORT", "name": "short", "asset_class": "currency", "inception_date": "2020-01-01"},
        ]).set_index("symbol")
        items = [{"ts_millis": 1_700_000_000_000 + i * 86_400_000, "close": "10", "turnover": "200000000"}
                 for i in range(200)]
        table = candidates.evaluate(meta, {"BOND": items, "SHORT": items[:199]}, 10_000)
        bond = table.set_index("symbol").loc["BOND"]
        short = table.set_index("symbol").loc["SHORT"]
        self.assertTrue(bond.eligible)
        self.assertFalse(short.eligible)
        self.assertIn("history", short.reasons)

    def test_credit_or_convertible_class_is_not_relabelled_as_cash(self):
        meta = pd.DataFrame([
            {"symbol": "BOND", "name": "城投债", "asset_class": "bond", "inception_date": "2020-01-01"},
        ]).set_index("symbol")
        items = [{"ts_millis": 1_700_000_000_000 + i * 86_400_000, "close": "10", "turnover": "200000000"}
                 for i in range(200)]
        row = candidates.evaluate(meta, {"BOND": items}, 10_000).iloc[0]
        self.assertEqual(row.asset_class, "bond")
        self.assertEqual(row["name"], "城投债")
