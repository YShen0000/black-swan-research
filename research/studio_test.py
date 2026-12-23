import unittest
from pathlib import Path


class DashboardMarkupTest(unittest.TestCase):
    def test_overview_chart_has_scoped_cursor_and_guide(self):
        html = (Path(__file__).with_name('studio.html')).read_text(encoding='utf8')
        self.assertIn('id="overviewCursor"', html)
        self.assertIn("'overviewPlot', 'overviewCursor'", html)
        self.assertIn("target.querySelector('#guide')", html)
        self.assertIn('targetId, cursorId)', html)
