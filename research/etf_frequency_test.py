import unittest

from . import etf_frequency


class EtfFrequencyTest(unittest.TestCase):
    def test_sampling_keeps_only_registered_rebalance_dates(self):
        months = ["20180131", "20180228", "20180330", "20180430", "20180531"]
        base = {day: {"510300.SH": 0.5} for day in months}
        states = {day: {"below_market": False} for day in months}
        plan = etf_frequency.sampled_plan(months, base, states, 3, "P0", ("510300.SH",))
        self.assertEqual(list(plan), ["20180131", "20180430"])

    def test_p3_requires_two_selected_weak_states(self):
        months = ["20180131", "20180228", "20180330", "20180430", "20180531", "20180629"]
        base = {day: {"510300.SH": 0.5, "518880.SH": 0.5} for day in months}
        states = {day: {"below_market": day in {"20180330", "20180531"}} for day in months}
        plan = etf_frequency.sampled_plan(months, base, states, 2, "P3", ("510300.SH", "518880.SH"))
        self.assertEqual(plan["20180131"], base["20180131"])
        self.assertEqual(plan["20180330"], base["20180330"])
        self.assertEqual(plan["20180531"], {"518880.SH": 0.5})


if __name__ == "__main__":
    unittest.main()
