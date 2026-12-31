import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from . import ftshare_guard


class FtshareGuardTest(unittest.TestCase):
    def test_run_records_retry_and_blocks_without_calling_check(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cooldown.json"
            result = ftshare_guard.run(
                lambda: {"status": "blocked", "retry_after_seconds": 120, "reason": "limited"},
                "CN83-FWD1-preflight-v1", path,
            )
            self.assertTrue(result["cooldown_recorded"])
            called = mock.Mock(side_effect=AssertionError("network check repeated"))
            blocked = ftshare_guard.run(called, "CN83-FWD1-preflight-v1", path)
            self.assertEqual(blocked["status"], "blocked")
            self.assertTrue(blocked["cooldown_guard"])
            called.assert_not_called()

    def test_expired_cooldown_allows_check(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cooldown.json"
            now = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
            ftshare_guard.record(path, "CN83-FWD1-preflight-v1", 10, "limited", now)
            with mock.patch.object(ftshare_guard, "_now", return_value=now):
                result = ftshare_guard.run(lambda: {"status": "ready"}, "CN83-FWD1-preflight-v1", path)
            self.assertEqual(result["status"], "blocked")
            with mock.patch.object(ftshare_guard, "_now", return_value=now + timedelta(seconds=11)):
                result = ftshare_guard.run(lambda: {"status": "ready"}, "CN83-FWD1-preflight-v1", path)
            self.assertEqual(result["status"], "ready")

    def test_active_cooldown_keeps_current_protocol_and_records_source_protocol(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cooldown.json"
            now = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
            ftshare_guard.record(path, "CN14-preflight-v1", 120, "limited", now)
            with mock.patch.object(ftshare_guard, "_now", return_value=now):
                result = ftshare_guard.run(lambda: {"status": "ready"}, "CN83-FWD1-preflight-v1", path)
            self.assertEqual(result["protocol"], "CN83-FWD1-preflight-v1")
            self.assertEqual(result["cooldown_protocol"], "CN14-preflight-v1")

    def test_unwritable_cooldown_does_not_hide_network_result(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "missing" / "cooldown.json"
            with mock.patch.object(ftshare_guard, "record", side_effect=OSError("read only")):
                result = ftshare_guard.run(
                    lambda: {"status": "blocked", "retry_after_seconds": 30},
                    "CN83-FWD1-preflight-v1", path,
                )
            self.assertEqual(result["status"], "blocked")
            self.assertFalse(result["cooldown_recorded"])
            self.assertIn("read only", result["cooldown_record_error"])


if __name__ == "__main__":
    unittest.main()
