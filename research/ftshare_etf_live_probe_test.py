import unittest

import pandas as pd

from .ftshare_etf_live_probe import summarize


class FTShareEtfLiveProbeTest(unittest.TestCase):
    def test_summary_keeps_missing_endpoint_symbols_explicit(self):
        frame = pd.DataFrame({
            "symbol": ["510300.SH", "511010.SH"],
            "day": ["20261229", "20261230"],
        })
        report = summarize(frame, ("510300.SH", "510500.SH", "511010.SH"), "20261229", "20261230")
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["missing"], ["510500.SH"])
        self.assertTrue(report["read_only"])
        self.assertFalse(report["historical_research_admission"])

    def test_complete_summary_is_healthy_without_price_values(self):
        frame = pd.DataFrame({
            "symbol": ["510300.SH", "511010.SH"],
            "day": ["20261229", "20261230"],
        })
        report = summarize(frame, ("510300.SH", "511010.SH"), "20261229", "20261230")
        self.assertEqual(report["status"], "healthy")
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["symbols"][0]["rows"], 1)


if __name__ == "__main__":
    unittest.main()
