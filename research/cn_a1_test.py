import unittest

from .cn_a1_matrix import COST_SCENARIOS, DELAYS, POLICIES, _auditable_signals


class CNA1ProtocolTest(unittest.TestCase):
    def test_grid_is_fixed(self):
        self.assertEqual(tuple(name for name, _ in COST_SCENARIOS), ('half', 'base', 'double'))
        self.assertEqual(tuple(value for _, value in COST_SCENARIOS), (0.5, 1.0, 2.0))
        self.assertEqual(DELAYS, (1, 2, 3))

    def test_signal_selection_requires_three_following_sessions(self):
        calendar = [
            '20200131', '20200203', '20200228', '20200302', '20200331',
            '20200401', '20200430', '20200504', '20200529', '20200601',
        ]
        plans = {policy: {day: {} for day in ('20200228', '20200331', '20200430')}
                 for policy in POLICIES}
        self.assertEqual(_auditable_signals(calendar, plans), ['20200228', '20200331', '20200430'])
