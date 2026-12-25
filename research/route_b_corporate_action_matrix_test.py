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


if __name__ == "__main__":
    unittest.main()
