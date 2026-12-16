import unittest

import pandas as pd

from .corporate_action_audit import events


class CorporateActionAuditTest(unittest.TestCase):
    def test_event_is_classified_without_using_future_rows(self):
        panel = pd.DataFrame([
            {"day": "20240102", "symbol": "600001.SH", "close": 10.0, "adj_factor": 1.0,
             "split": 0.0, "dividend": 0.0, "st": False, "suspended": False},
            {"day": "20240103", "symbol": "600001.SH", "close": 5.0, "adj_factor": 2.0,
             "split": 1.0, "dividend": 0.0, "st": False, "suspended": False},
        ])
        result = events(panel, ["20240102", "20240103"])
        self.assertEqual(len(result), 1)
        self.assertEqual(result.loc[0, "classification"], "within_threshold")


if __name__ == "__main__":
    unittest.main()
