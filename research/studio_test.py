import unittest
from pathlib import Path

from .studio import paper_targets


class DashboardMarkupTest(unittest.TestCase):
    def test_overview_chart_has_scoped_cursor_and_guide(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        self.assertIn('id="overviewCursor"', html)
        self.assertIn("'overviewPlot', 'overviewCursor'", html)
        self.assertIn("target.querySelector('#guide')", html)
        self.assertIn('targetId, cursorId)', html)

    def test_paper_targets_are_read_only_and_capital_complete(self):
        report = paper_targets()
        self.assertTrue(report['read_only'])
        self.assertFalse(report['broker_order_submitted'])
        self.assertEqual(len(report['targets']), 6)
        self.assertEqual({row['capital'] for row in report['targets']}, {10000, 100000, 1000000})
        self.assertEqual({row['policy'] for row in report['targets']}, {'P0', 'P3'})

    def test_home_renders_paper_target_card_and_api_fallback(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        self.assertIn('id="paperTargets"', html)
        self.assertIn("api('/api/paper-targets')", html)
        self.assertIn('A 线纸面目标', html)
        self.assertIn('broker_order_submitted', (Path(__file__).with_name('studio.py')).read_text(encoding='utf8'))
        self.assertIn('纸面目标不可用', html)

    def test_home_renders_exposure_diagnostic_card(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        studio = (Path(__file__).with_name('studio.py')).read_text(encoding='utf8')
        self.assertIn('id="exposureAudit"', html)
        self.assertIn("api('/api/exposure-audit')", html)
        self.assertIn('A 线暴露拆解', html)
        self.assertIn("self.path == '/api/exposure-audit'", studio)
