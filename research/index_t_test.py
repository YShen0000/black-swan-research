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
        panel.loc[(calendar[-2], "510300.SH"), "close"] = 101.0
        panel.loc[(calendar[-1], "510300.SH"), "close"] = 102.0
        panel.loc[(calendar[-1], "510300.SH"), "turnover"] = 2500.0
        panel.loc[(calendar[-1], "510500.SH"), "turnover"] = 2500.0
        targets = index_volume.plan(panel, calendar)
        self.assertNotIn(calendar[-2], targets)
        panel.loc[(calendar[-2], "510300.SH"), "turnover"] = 2500.0
        panel.loc[(calendar[-2], "510500.SH"), "turnover"] = 2500.0
        targets = index_volume.plan(panel, calendar)
        self.assertIn(calendar[-1], targets)
        self.assertEqual(set(targets[calendar[-1]]), {"510300.SH", "510500.SH"})

    def test_trend_break_sends_explicit_exit_and_requires_fresh_event(self):
        calendar, panel = self._panel()
        for symbol in index_volume.BROAD_ETFS[:2]:
            panel.loc[(calendar[-4], symbol), "turnover"] = 2000.0
        for day, price in zip(calendar[-4:], (104., 101., 99., 105.)):
            panel.loc[(day, index_volume.INDEX), "close"] = price
        targets = index_volume.plan(panel, calendar)
        self.assertEqual(sum(targets[calendar[-4]].values()), 0.5)
        self.assertEqual(sum(targets[calendar[-3]].values()), 0.5)
        self.assertEqual(targets[calendar[-2]], {})
        self.assertNotIn(calendar[-1], targets)
        self.assertEqual(index_volume.plan(panel, calendar[:-1]), targets)

    def test_unexplained_missing_session_cannot_shorten_history(self):
        calendar, panel = self._panel()
        with self.assertRaisesRegex(ValueError, "missing"):
            index_volume.plan(panel.drop((calendar[10], index_volume.INDEX)), calendar)

    def test_event_alias_is_not_required_for_volume_proxy(self):
        calendar, panel = self._panel()
        panel.loc[(calendar[-1], "510300.SH"), "close"] = 101.0
        panel.loc[(calendar[-1], "510300.SH"), "turnover"] = 2500.0
        panel.loc[(calendar[-1], "510500.SH"), "turnover"] = 2500.0
        wide = panel["close"].unstack().add_prefix("close_").join(
            panel["turnover"].unstack().add_prefix("turnover_")
        )
        self.assertEqual(
            paper_index.weights(wide, calendar[-1], "VP"),
            paper_index.weights(wide, calendar[-1], "NT"),
        )

    def test_history_accepts_arrow_numeric_columns(self):
        calendar = pd.date_range("2020-01-01", periods=3, freq="D").strftime("%Y%m%d")
        values = pd.DataFrame({
            symbol: pd.Series([100.0, 101.0, 102.0], index=calendar,
                              dtype="float64[pyarrow]")
            for symbol in index_volume.BROAD_ETFS
        })
        index_volume.check_history(values)

    def test_event_table_accepts_arrow_string_turnover(self):
        calendar, panel = self._panel()
        panel["turnover"] = panel["turnover"].astype("string[pyarrow]")
        panel.loc[(calendar[-1], "510300.SH"), "turnover"] = "2500"
        panel.loc[(calendar[-1], "510500.SH"), "turnover"] = "2500"
        self.assertTrue(index_volume.event_table(panel, calendar).loc[calendar[-1], "event"])


if __name__ == "__main__":
    unittest.main()
