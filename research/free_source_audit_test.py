import tempfile
import unittest
from pathlib import Path

from . import free_source_audit


class FreeSourceAuditTest(unittest.TestCase):
    def test_missing_sources_fail_closed_and_are_read_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            before = sorted(root.iterdir())
            report = free_source_audit.audit(factor_repo=root, at="2026-12-25T00:00:00+00:00")
            self.assertEqual(report["status"], "missing")
            self.assertFalse(report["route_b_admission"])
            self.assertFalse(report["broker_order_submitted"])
            self.assertEqual(before, sorted(root.iterdir()))
            self.assertEqual(report["checked_at"], "2026-12-25T00:00:00+00:00")

    def test_invalid_parquet_is_not_admitted(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "external/free/rights_issue.parquet"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"not parquet")
            report = free_source_audit.audit(factor_repo=root)
            item = next(row for row in report["files"] if row["id"] == "akshare_rights_issue")
            self.assertEqual(item["status"], "invalid")
            self.assertFalse(report["route_b_admission"])


if __name__ == "__main__":
    unittest.main()
