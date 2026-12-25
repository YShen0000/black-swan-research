import unittest

import pandas as pd

from . import identity_evidence_matrix


class IdentityEvidenceMatrixTest(unittest.TestCase):
    def test_keeps_unverified_fields_explicit(self):
        gate = pd.DataFrame([{
            "old_code": "000001", "new_code": "000002", "market": "SZ",
            "switch_date": "20200102", "old_last_trade_dt": "20200101",
            "new_first_trade_dt": "20200103", "announcement_rows": 4,
            "strong_announcement_rows": 1, "announcement_date_precision": "date_only_or_unverified",
            "available_at": "", "economic_continuity": "unverified", "status": "code_only",
            "mapping_allowed": False, "reason": "unverified",
        }])
        sample = pd.DataFrame([{
            "old_code": "000001", "new_code": "000002", "nearby_rows": 4, "strong_rows": 1,
        }])
        row = identity_evidence_matrix.build(gate, sample).iloc[0]
        self.assertEqual(row.observed_trade_gap_days, 2)
        self.assertFalse(row.available_at_verified)
        self.assertFalse(row.mapping_allowed)
        self.assertEqual(row.decision, "isolate")
        self.assertIn("economic-security continuity unverified", row.blockers)


if __name__ == "__main__":
    unittest.main()
