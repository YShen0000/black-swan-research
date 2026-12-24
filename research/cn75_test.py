import unittest

from . import cn75


class CN75Test(unittest.TestCase):
    def test_target_is_fixed_and_sums_to_one(self):
        self.assertEqual(cn75.TARGET, {
            "510300.SH": 0.50,
            "511010.SH": 0.25,
            "518880.SH": 0.25,
        })
        self.assertAlmostEqual(sum(cn75.TARGET.values()), 1.0)

    def test_fixed_plan_uses_month_ends_only(self):
        plan = cn75.fixed_plan(["20171229", "20180131", "20180201", "20180228", "20180301"])
        self.assertEqual(list(plan), ["20180131", "20180228"])
        self.assertEqual(plan["20180131"], cn75.TARGET)
        self.assertNotIn("511220.SH", cn75.TARGET)
        self.assertNotIn("511180.SH", cn75.TARGET)
