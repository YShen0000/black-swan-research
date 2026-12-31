import unittest
from datetime import datetime
from unittest import mock

import numpy as np
import pandas as pd
from ftshare.exceptions import FtshareHTTPError

from . import forward_cn83, forward_cn83_preflight
from .freeze import ETFS


class ForwardCn83Test(unittest.TestCase):
    def setUp(self):
        self.sessions = pd.date_range("2026-05-01", periods=200, freq="D").strftime("%Y%m%d").tolist()
        self.sessions[-1] = "20261231"
        index = pd.MultiIndex.from_product([self.sessions, sorted(ETFS)], names=["day", "symbol"])
        self.data = pd.DataFrame({
            "open": 1.0,
            "close": 1.0,
            "volume": 1.0,
            "adj_factor": 1.0,
        }, index=index)
        self.days = ["20261231", "20270104", "20270105"]

    def test_target_uses_only_cutoff_panel_and_fixed_key(self):
        expected = {sorted(ETFS)[0]: 0.5}
        with mock.patch.object(forward_cn83.cn83, "plans", return_value={forward_cn83.TARGET_KEY: {"20261231": expected}}) as plans:
            actual = forward_cn83.target(self.data, self.days)
        self.assertEqual(actual, expected)
        plans.assert_called_once_with(self.sessions + self.days[1:], self.data)

    def test_target_recognizes_cutoff_month_end_with_execution_boundary(self):
        self.assertEqual(forward_cn83.target(self.data, self.days), {})

    def test_rejects_extra_or_missing_execution_sessions(self):
        with self.assertRaises(ValueError):
            forward_cn83.target(self.data, self.days[:2])

    def test_preflight_is_read_only_and_waits_before_four_pm(self):
        stamp = datetime(2026, 12, 31, 15, 30, tzinfo=forward_cn83.ZONE)
        with mock.patch.object(forward_cn83_preflight.forward_cn83, "fingerprint", return_value="v"), \
             mock.patch.object(forward_cn83_preflight.forward_cn83, "read_journal", return_value={}):
            result = forward_cn83_preflight.check(stamp, ["20261231", "20270104", "20270105"])
        self.assertEqual(result["status"], "wait")
        self.assertTrue(result["read_only"])
        self.assertFalse(result["future_returns_recorded"])
        self.assertFalse(result["broker_order_submitted"])

    def test_preflight_ready_on_confirmed_month_end(self):
        stamp = datetime(2026, 12, 31, 16, 30, tzinfo=forward_cn83.ZONE)
        with mock.patch.object(forward_cn83_preflight.forward_cn83, "fingerprint", return_value="v"), \
             mock.patch.object(forward_cn83_preflight.forward_cn83, "read_journal", return_value={}):
            result = forward_cn83_preflight.check(stamp, ["20261231", "20270104", "20270105"])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["execution_days"], ["20261231", "20270104", "20270105"])

    def test_preflight_blocks_cleanly_on_ftshare_http_error(self):
        stamp = datetime(2026, 12, 31, 16, 30, tzinfo=forward_cn83.ZONE)
        error = FtshareHTTPError(403, "https://market.ft.tech/calendar", "temporarily_banned")
        with mock.patch.object(forward_cn83_preflight.forward_cn83, "fingerprint", return_value="v"), \
             mock.patch.object(forward_cn83_preflight.forward_cn83, "read_journal", return_value={}), \
             mock.patch.object(forward_cn83_preflight, "_calendar_from_ftshare", side_effect=error):
            result = forward_cn83_preflight.check(stamp)
        self.assertEqual(result["status"], "blocked")
        self.assertIn("FtshareHTTPError", result["reason"])
        self.assertNotIn("retry_after_seconds", result)
        self.assertTrue(result["read_only"])

    def test_preflight_reports_ftshare_retry_after_seconds(self):
        stamp = datetime(2026, 12, 31, 16, 30, tzinfo=forward_cn83.ZONE)
        error = FtshareHTTPError(
            403, "https://market.ft.tech/calendar",
            '{"data":{"retry_after":80736},"msg":"temporarily_banned"}',
        )
        with mock.patch.object(forward_cn83_preflight.forward_cn83, "fingerprint", return_value="v"), \
             mock.patch.object(forward_cn83_preflight.forward_cn83, "read_journal", return_value={}), \
             mock.patch.object(forward_cn83_preflight, "_calendar_from_ftshare", side_effect=error):
            result = forward_cn83_preflight.check(stamp)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["retry_after_seconds"], 80736)

    def test_guarded_preflight_uses_injected_calendar_without_cooldown_file(self):
        with mock.patch.object(forward_cn83_preflight.ftshare_guard, "run") as guarded:
            result = forward_cn83_preflight.guarded_check(
                datetime(2026, 12, 31, 16, 30, tzinfo=forward_cn83.ZONE), self.days
            )
        self.assertEqual(result["status"], "ready")
        guarded.assert_not_called()


if __name__ == "__main__":
    unittest.main()
