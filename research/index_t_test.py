import unittest

import numpy as np
import pandas as pd

from . import index_volume, paper_index


class IndexVolumeTest(unittest.TestCase):
    def _panel(self, days=260):
        calendar = pd.date_range("2020-01-01", periods=days, freq="D").strftime("%Y%m%d")
        rows = []
        for symbol in index_volume.BROAD_ETFS:
            for day in calendar:
                rows.append((day, symbol, 100.0, 1000.0))
        return calendar.tolist(), pd.DataFrame(rows, columns=["day", "symbol", "close", "turnover"]).set_index(["day", "symbol"])

    def test_requires_two_etfs_to_show_a_surge(self):
        calendar, panel = self._panel()
        panel.loc[(calendar[-1], "510300.SH"), "turnover"] = 2500.0
        self.assertFalse(index_volume.event_table(panel, calendar).loc[calendar[-1], "event"])
        panel.loc[(calendar[-1], "510500.SH"), "turnover"] = 2500.0
        self.assertTrue(index_volume.event_table(panel, calendar).loc[calendar[-1], "event"])

    def test_current_volume_does_not_change_prior_signal(self):
        calendar, panel = self._panel()
        base = index_volume.event_table(panel, calendar)
        changed = panel.copy()
        changed.loc[(calendar[-1], "510300.SH"), "turnover"] = 999999.0
        changed_table = index_volume.event_table(changed, calendar)
        pd.testing.assert_frame_equal(base.iloc[:-1], changed_table.iloc[:-1])

    def test_plan_is_cash_before_event_and_basket_after_event(self):
        calendar, panel = self._panel()
        panel.loc[(calendar[-1], "510300.SH"), "turnover"] = 2500.0
        panel.loc[(calendar[-1], "510500.SH"), "turnover"] = 2500.0
        targets = index_volume.plan(panel, calendar)
        self.assertNotIn(calendar[-2], targets)
        panel.loc[(calendar[-2], "510300.SH"), "turnover"] = 2500.0
        panel.loc[(calendar[-2], "510500.SH"), "turnover"] = 2500.0
        targets = index_volume.plan(panel, calendar)
        self.assertIn(calendar[-1], targets)
        self.assertEqual(set(targets[calendar[-1]]), {"510300.SH", "510500.SH"})

    def test_event_alias_is_not_required_for_volume_proxy(self):
        calendar, panel = self._panel()
        panel.loc[(calendar[-1], "510300.SH"), "turnover"] = 2500.0
        panel.loc[(calendar[-1], "510500.SH"), "turnover"] = 2500.0
        wide = panel["close"].unstack().add_prefix("close_").join(
            panel["turnover"].unstack().add_prefix("turnover_")
        )
        self.assertEqual(
            paper_index.weights(wide, calendar[-1], "VP"),
            paper_index.weights(wide, calendar[-1], "NT"),
        )


if __name__ == "__main__":
    unittest.main()
