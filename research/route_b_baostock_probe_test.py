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
