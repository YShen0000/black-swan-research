import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from . import organization


class OrganizationAuditTest(unittest.TestCase):
    def test_current_control_plane_is_consistent(self):
        report = organization.audit()
        self.assertEqual(report["status"], "ready")
        self.assertTrue(report["read_only"])
        self.assertEqual(report["counts"]["branches"], 9)
        self.assertEqual(report["counts"]["routes"], 147)
        self.assertEqual(report["counts"]["experiments"], 87)
        self.assertTrue(report["checks"]["documentation"]["passed"])
        self.assertTrue(all(check["passed"] for check in report["checks"].values()))
        self.assertFalse(report["provenance"]["promotion_allowed"])
        self.assertGreater(report["provenance"]["blocked"], 0)

    def test_documentation_check_detects_stale_counts(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("PROGRAM.md", "WORKBENCH.md", "ROADMAP_AB.md"):
                (root / name).write_text("`1` 个分支、`2` 个路线节点、`3` 个实验", encoding="utf8")
            errors = organization._documentation_errors(
                root, {"branches": 9, "routes": 143, "experiments": 83}
            )
        self.assertEqual(len(errors), 3)

    def test_performance_key_collision_is_reported(self):
        errors = organization._performance_key_errors([
            {"id": "CN1", "performance_keys": ["CN1:P0"]},
            {"id": "CN2", "performance_keys": ["CN1:P0"]},
        ])
        self.assertEqual(errors, ["performance key CN1:P0 is owned by both CN1 and CN2"])


if __name__ == "__main__":
    unittest.main()
