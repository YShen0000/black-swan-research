import unittest

from . import route_b_baostock_probe as probe


class BaoStockProbeTest(unittest.TestCase):
    def test_stock_pattern_excludes_index_codes(self):
        self.assertTrue(probe.is_stock_code("sh.600000"))
        self.assertTrue(probe.is_stock_code("sz.300001"))
        self.assertFalse(probe.is_stock_code("sh.000001"))

    def test_probe_contract_is_fail_closed(self):
        self.assertFalse(probe.probe.__doc__)
        self.assertFalse(probe.SAMPLES == ())
        self.assertFalse("available_at" in probe.FIELDS)

    def test_stock_basic_summary_keeps_listing_fields_as_evidence_only(self):
        fields = ["code", "code_name", "ipoDate", "outDate", "type", "status"]
        rows = [
            ["sh.600000", "A", "1999-11-10", "", "1", "1"],
            ["sh.600001", "B", "1998-01-01", "2020-02-03", "1", "0"],
            ["sh.000001", "index", "1991-07-15", "", "2", "1"],
        ]
        report = probe.stock_basic_summary(fields, rows, samples=("sh.600000", "sh.600001"))
        self.assertEqual(report["stock_rows"], 2)
        self.assertEqual(report["delisted_stock_rows"], 1)
        self.assertEqual(report["matched_samples"]["sh.600001"]["outDate"], "2020-02-03")
