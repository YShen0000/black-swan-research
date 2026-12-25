import unittest
from datetime import datetime
from unittest import mock

from . import forward, forward_preflight


class ForwardPreflightTest(unittest.TestCase):
    def setUp(self):
        self.stamp = datetime(2026, 12, 31, 16, 30, tzinfo=forward.ZONE)
        self.calendar = ['20261230', '20261231', '20270104', '20270105']

    def test_waits_before_recording_window_without_calendar_call(self):
        with mock.patch.object(forward_preflight.forward, 'fingerprint', return_value='v'), \
             mock.patch.object(forward_preflight.forward, 'read_journal', return_value={}):
            report = forward_preflight.check(self.stamp.replace(hour=15), self.calendar)
        self.assertEqual(report['status'], 'wait')
        self.assertTrue(report['read_only'])
        self.assertFalse(report['future_returns_recorded'])
        self.assertEqual(report['estimated_window'], '2026-12-31 16:00 Asia/Shanghai')

    def test_ready_on_confirmed_month_end(self):
        with mock.patch.object(forward_preflight.forward, 'fingerprint', return_value='v'), \
             mock.patch.object(forward_preflight.forward, 'read_journal', return_value={}):
            report = forward_preflight.check(self.stamp, self.calendar)
        self.assertEqual(report['status'], 'ready')
        self.assertEqual(report['execution_days'], ['20261231', '20270104', '20270105'])
        self.assertFalse(report['broker_order_submitted'])

    def test_waits_when_today_is_not_month_end(self):
        stamp = self.stamp.replace(day=30)
        calendar = ['20261230', '20261231', '20270104', '20270105']
        with mock.patch.object(forward_preflight.forward, 'fingerprint', return_value='v'), \
             mock.patch.object(forward_preflight.forward, 'read_journal', return_value={}):
            report = forward_preflight.check(stamp, calendar)
        self.assertEqual(report['status'], 'wait')
        self.assertIsNone(report['confirmed_signal'])

    def test_blocks_missing_months_and_duplicate_seal(self):
        with mock.patch.object(forward_preflight.forward, 'MONTHS', ('202612', '202701')), \
             mock.patch.object(forward_preflight.forward, 'fingerprint', return_value='v'), \
             mock.patch.object(forward_preflight.forward, 'read_journal', return_value={}):
            report = forward_preflight.check(self.stamp.replace(month=1), self.calendar)
        self.assertEqual(report['status'], 'blocked')

        entry = {'202612': {'sha256': 'x'}}
        with mock.patch.object(forward_preflight.forward, 'fingerprint', return_value='v'), \
             mock.patch.object(forward_preflight.forward, 'read_journal', return_value=entry):
            report = forward_preflight.check(self.stamp, self.calendar)
        self.assertEqual(report['status'], 'already_sealed')
