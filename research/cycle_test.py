import unittest

from .cycle import next_actions


class CycleTest(unittest.TestCase):
    def test_waiting_preflight_does_not_recommend_seal(self):
        actions = next_actions(
            {"status": "ready", "checks": {"route_b_gate": {"allowed": False}}},
            {"status": "wait"},
            {"status": "wait"},
        )
        self.assertTrue(any("等待合法窗口" in item for item in actions))
        self.assertFalse(any("两个真实 preflight 都 ready" in item for item in actions))

    def test_ready_preflight_recommends_two_seals(self):
        actions = next_actions(
            {"status": "ready", "checks": {"route_b_gate": {"allowed": True}}},
            {"status": "ready"},
            {"status": "ready"},
        )
        self.assertTrue(any("两个真实 preflight 都 ready" in item for item in actions))

    def test_unhealthy_system_is_first_action(self):
        actions = next_actions(
            {"status": "error", "checks": {"route_b_gate": {"allowed": False}}},
            {"status": "ready"},
            {"status": "ready"},
        )
        self.assertEqual(actions[0], "先修复 research.health，再运行任何研究流程。")

    def test_unreachable_dashboard_is_actionable(self):
        actions = next_actions(
            {"status": "ready", "checks": {"route_b_gate": {"allowed": False}}},
            {"status": "wait"},
            {"status": "wait"},
            {"status": "unreachable"},
        )
        self.assertTrue(any("启动 python3 -m research.studio" in item for item in actions))


if __name__ == "__main__":
    unittest.main()
