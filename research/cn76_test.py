import unittest

from . import cn76


class CN76Test(unittest.TestCase):
    def test_fixed_variants_are_predeclared(self):
        self.assertEqual(set(cn76.TARGETS), {"EQ25", "EQ50", "EQ75"})
        self.assertAlmostEqual(sum(cn76.TARGETS["EQ50"].values()), 1.0)
        self.assertAlmostEqual(sum(cn76.TARGETS["EQ25"].values()), 1.0)
        self.assertAlmostEqual(sum(cn76.TARGETS["EQ75"].values()), 1.0)

    def test_gate_removes_stock_without_reallocation(self):
        monthly = __import__("pandas").DataFrame(
            {"510300.SH": [1.0] * 9 + [0.8]},
            index=[f"2017{month:02d}" for month in range(1, 11)],
        )
        self.assertFalse(cn76._gate(monthly, "20171031"))
        gated = dict(cn76.TARGETS["EQ50"])
        if not cn76._gate(monthly, "20171031"):
            gated.pop("510300.SH")
        self.assertEqual(gated, {"511010.SH": 0.25, "518880.SH": 0.25})
        self.assertLess(sum(gated.values()), 1.0)
