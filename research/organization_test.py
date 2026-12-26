import unittest

from . import organization


class OrganizationAuditTest(unittest.TestCase):
    def test_current_control_plane_is_consistent(self):
        report = organization.audit()
        self.assertEqual(report["status"], "ready")
        self.assertTrue(report["read_only"])
        self.assertEqual(report["counts"]["branches"], 9)
        self.assertEqual(report["counts"]["routes"], 140)
        self.assertEqual(report["counts"]["experiments"], 80)
        self.assertTrue(all(check["passed"] for check in report["checks"].values()))


if __name__ == "__main__":
    unittest.main()
