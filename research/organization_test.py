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
        self.assertEqual(report["counts"]["routes"], 143)
        self.assertEqual(report["counts"]["experiments"], 83)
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


if __name__ == "__main__":
    unittest.main()
