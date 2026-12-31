import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import cycle


class CycleTest(unittest.TestCase):
    class Response:
        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(self.payload).encode("utf-8")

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

    def test_stale_dashboard_is_actionable(self):
        actions = cycle.next_actions(
            {"status": "ready", "checks": {"route_b_gate": {"allowed": False}}},
            {"status": "wait"},
            {"status": "wait"},
            {"status": "stale"},
        )
        self.assertTrue(any("控制面已过期" in item for item in actions))

    def test_dashboard_health_without_control_plane_is_stale(self):
        with patch.object(cycle.urllib.request, "urlopen", return_value=self.Response({"status": "ready"})):
            report = cycle._dashboard_health("http://127.0.0.1:8876")
        self.assertEqual(report["status"], "stale")

    def test_dashboard_health_reports_current_control_plane(self):
        payload = {
            "status": "ready",
            "checks": {"route_b_gate": {"allowed": False}},
            "future_returns_recorded": False,
            "control_plane": {"stale": False, "loaded_hash": "abc"},
        }
        with patch.object(cycle.urllib.request, "urlopen", return_value=self.Response(payload)):
            report = cycle._dashboard_health("http://127.0.0.1:8876")
        self.assertEqual(report["status"], "ready")
        self.assertFalse(report["control_plane"]["stale"])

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
