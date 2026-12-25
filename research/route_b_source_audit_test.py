import sqlite3
import tempfile
import unittest
from pathlib import Path

from .route_b_source_audit import audit


class RouteBSourceAuditTest(unittest.TestCase):
    def _db(self) -> Path:
        handle = tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False)
        handle.close()
        path = Path(handle.name)
        connection = sqlite3.connect(path)
        connection.executescript(
            """
            CREATE TABLE market_events (
                event_time TEXT, source_published_at TEXT
            );
            CREATE TABLE fundamental_events (
                available_at TEXT, period_key TEXT
            );
            CREATE TABLE security_status_events (
                status_date TEXT, source_published_at TEXT
            );
            CREATE TABLE market_snapshots (
                trade_date TEXT, decision_eligible INTEGER, cutoff_at TEXT
            );
            INSERT INTO market_events VALUES ('2021-02-25T15:00:00+08:00', '2026-12-25T15:05:00+08:00');
            INSERT INTO fundamental_events VALUES ('2026-10-12T15:00:00+08:00', '20261225|point_in_time|market');
            INSERT INTO fundamental_events VALUES ('2026-10-12T15:00:00+08:00', '00000000|unavailable|consolidated');
            INSERT INTO security_status_events VALUES ('20260714', '2026-07-14T11:00:00+08:00');
            INSERT INTO market_snapshots VALUES ('20261225', 1, '2026-12-25T15:05:00+08:00');
            """
        )
        connection.commit()
        connection.close()
        self.addCleanup(path.unlink, missing_ok=True)
        return path

    def test_audit_is_read_only_and_fail_closed(self):
        report = audit(self._db(), at="2026-12-25T16:00:00+08:00")
        self.assertEqual(report["status"], "audited")
        self.assertTrue(report["read_only"])
        self.assertFalse(report["broker_order_submitted"])
        self.assertEqual(report["coverage"]["market_events"]["rows"], 1)
        self.assertEqual(report["coverage"]["fundamental_events"]["point_in_time_rows"], 1)
        self.assertEqual(report["schema"]["table_count"], 4)
        self.assertIn("fundamental_events", report["schema"]["tables"])
        fundamental = next(row for row in report["schema"]["candidate_fields"]
                           if row["table"] == "fundamental_events")
        self.assertIn("available_at", fundamental["columns"])
        self.assertEqual(len(report["schema"]["schema_sha256"]), 64)
        self.assertIn("insufficient", report["decision"])
        self.assertGreaterEqual(len(report["reasons"]), 3)

    def test_missing_database_does_not_create_admission(self):
        report = audit(Path("/tmp/does-not-exist-route-b.sqlite3"), at="2026-12-25T16:00:00+08:00")
        self.assertEqual(report["status"], "missing")
        self.assertFalse(report["read_only"] is False)
        self.assertFalse(report["broker_order_submitted"])
        self.assertFalse(report["decision"].startswith("passed"))


if __name__ == "__main__":
    unittest.main()
