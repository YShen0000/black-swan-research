import unittest

from .cn120 import RETRIES, auditable_signals, repeated_plan
from .cn_a1_matrix import POLICIES


class CN120ProtocolTest(unittest.TestCase):
    def test_retry_grid_is_fixed(self):
        self.assertEqual(RETRIES, (0, 1, 2, 3))

    def test_signal_selection_reserves_delay_and_retry_horizon(self):
        calendar = [
            "20200131", "20200203", "20200228", "20200302", "20200331",
            "20200401", "20200430", "20200504", "20200529", "20200601",
        ]
        plans = {policy: {day: {} for day in ("20200228", "20200331", "20200430")}
                 for policy in POLICIES}
        self.assertEqual(auditable_signals(calendar, plans, max_delay=2, max_retries=2),
                         ["20200228", "20200331"])

    def test_repeated_plan_keeps_one_frozen_target(self):
        calendar = ["20200131", "20200203", "20200228", "20200302"]
        weights = {"510300.SH": 0.5, "159915.SZ": 0.5}
        plan = repeated_plan(calendar, "20200131", weights, 2)
        self.assertEqual(list(plan), ["20200131", "20200203", "20200228"])
        self.assertEqual(plan["20200203"], weights)
        self.assertIsNot(plan["20200203"], weights)

    def test_repeated_plan_rejects_unknown_horizon(self):
        with self.assertRaises(ValueError):
            repeated_plan(["20200131", "20200203"], "20200131", {}, 4)
