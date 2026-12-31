import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import cycle


class CycleTest(unittest.TestCase):
    def test_waiting_preflight_does_not_recommend_seal(self):
        actions = cycle.next_actions(
            {"status": "ready", "checks": {"route_b_gate": {"allowed": False}}},
            {"status": "wait"},
            {"status": "wait"},
        )
        self.assertTrue(any("等待合法窗口" in item for item in actions))
        self.assertFalse(any("两个真实 preflight 都 ready" in item for item in actions))

    def test_ready_preflight_recommends_two_seals(self):
        actions = cycle.next_actions(
            {"status": "ready", "checks": {"route_b_gate": {"allowed": True}}},
            {"status": "ready"},
            {"status": "ready"},
        )
        self.assertTrue(any("两个真实 preflight 都 ready" in item for item in actions))

    def test_unhealthy_system_is_first_action(self):
        actions = cycle.next_actions(
            {"status": "error", "checks": {"route_b_gate": {"allowed": False}}},
            {"status": "ready"},
            {"status": "ready"},
        )
        self.assertEqual(actions[0], "先修复 research.health，再运行任何研究流程。")

    def test_unreachable_dashboard_is_actionable(self):
        actions = cycle.next_actions(
            {"status": "ready", "checks": {"route_b_gate": {"allowed": False}}},
            {"status": "wait"},
            {"status": "wait"},
            {"status": "unreachable"},
        )
        self.assertTrue(any("启动 python3 -m research.studio" in item for item in actions))

    def test_invalid_run_manifest_is_actionable(self):
        actions = cycle.next_actions(
            {"status": "ready", "checks": {"route_b_gate": {"allowed": False}}},
            {"status": "wait"},
            {"status": "wait"},
            runs={"runs": [{"status": "invalid"}]},
        )
        self.assertTrue(any("无效的 experiment run manifest" in item for item in actions))

    def test_roadmap_report_does_not_write_index(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "roadmap.json").write_text(json.dumps({"schema_version": "x"}))
            index = root / "roadmap_index.json"
            index.write_text("sentinel")
            with patch.object(cycle.roadmap_module, "load", return_value={
                "as_of": "20261231", "counts": {"branches": 1}
            }):
                report = cycle._roadmap_report()
            self.assertEqual(report["status"], "ready")
            self.assertEqual(index.read_text(), "sentinel")


if __name__ == "__main__":
    unittest.main()
