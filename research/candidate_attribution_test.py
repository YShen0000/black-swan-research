import unittest

import pandas as pd

from .candidate_attribution import _metrics


class CandidateAttributionTest(unittest.TestCase):
    def test_metrics_accepts_zero_return_path(self):
        days = pd.Index(["20260101", "20260102", "20260103"])
        cagr, drawdown = _metrics(pd.Series([0., 0., 0.], index=days), days)
        self.assertEqual(cagr, 0.)
        self.assertEqual(drawdown, 0.)


if __name__ == "__main__":
    unittest.main()
