import unittest

import pandas as pd

from . import route_b_corporate_action_matrix as matrix


class CorporateActionMatrixTest(unittest.TestCase):
    def test_classifies_halt_and_distribution_without_calling_it_resolved(self):
        frame = pd.DataFrame([{
            "symbol": "600518.SH", "day": "20211215", "st": True, "split": 1.8,
            "adj_factor": 1.0651, "missing_days": 1, "full_day_halts": 0,
            "factor_rows": 1, "factor": 1.0651, "distribution_rows": 1,
            "announced": "20211210", "bonus": 0., "reserves": 1.8,
        }])
        row = matrix.build_large(frame).iloc[0]
        self.assertEqual(row.evidence_class, "distribution_and_factor")
        self.assertFalse(row.independent_explanation)
        self.assertEqual(row.decision, "hold_blocked")

    def test_separates_company_share_change_from_holder_entitlement(self):
        large = pd.DataFrame([{
            "symbol": "600518.SH", "day": "20211215", "st": True, "split": 1.8,
            "adj_factor": 1.0651, "missing_days": 1, "full_day_halts": 0,
            "factor_rows": 1, "factor": 1.0651, "distribution_rows": 1,
            "announced": "20211210", "bonus": 0., "reserves": 1.8,
        }])
        changes = pd.DataFrame([{
            "symbol": "600518", "exchange": "SH", "date": "2021-12-15",
            "total_shares": 13863866690, "reason": "转增股上市",
        }, {
            "symbol": "600518", "exchange": "SH", "date": "2019-04-15",
            "total_shares": 4973861675, "reason": "股权激励限售股上市",
        }])
        row = matrix.build_large(large, changes).iloc[0]
        self.assertEqual(row.evidence_class, "share_change_and_factor")
        self.assertEqual(row.share_change_rows, 1)
        self.assertAlmostEqual(row.share_change_total_ratio, 1.787344642, places=6)
        self.assertFalse(row.independent_explanation)

    def test_classifies_calendar_halts(self):
        frame = pd.DataFrame([{
            "symbol": "600733.SH", "day": "20180927", "st": False, "split": 0.,
            "adj_factor": 4., "missing_days": 158, "full_day_halts": 158,
            "factor_rows": 1, "factor": 4., "distribution_rows": 0,
            "announced": "", "bonus": "", "reserves": "",
        }])
        row = matrix.build_large(frame).iloc[0]
        self.assertEqual(row.evidence_class, "halt_and_factor")
        self.assertIn("resume", row.remaining_gap)

    def test_cross_checks_rights_issue_window_without_resolving_holder_entitlement(self):
        large = pd.DataFrame([{
            "symbol": "002074.SZ", "day": "20171127", "st": False, "split": 0.,
            "adj_factor": 1.0, "missing_days": 6, "full_day_halts": 6,
            "factor_rows": 1, "factor": 1.0, "distribution_rows": 0,
            "announced": "", "bonus": "", "reserves": "",
        }])
        rights = pd.DataFrame([{
            "symbol": "002074", "exchange": "SZ", "record_date": "2017-11-16",
            "pay_end": "2017-11-23", "list_date": "2017-12-05", "ratio": 0.3,
            "shares_before": 876420000, "shares_after": 1136650819,
        }])
        row = matrix.build_large(large, rights_issue=rights).iloc[0]
        self.assertEqual(row.evidence_class, "halt_plus_rights_issue_and_factor")
        self.assertTrue(row.company_action_fact)
        self.assertEqual(row.rights_issue_rows, 1)
        self.assertFalse(row.independent_explanation)
        self.assertEqual(row.decision, "hold_blocked")


if __name__ == "__main__":
    unittest.main()
