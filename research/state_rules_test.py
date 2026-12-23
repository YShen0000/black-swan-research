import unittest

import pandas as pd

from .state_rules import KEYS, STOCK_ETFS, exposure_frame, exposures, overlay, states


class StateRulesTest(unittest.TestCase):
    def test_future_month_does_not_change_prior_state(self):
        symbols = list(STOCK_ETFS) + ["511010.SH", "518880.SH"]
        months = pd.Index([f"2020{i:02d}28" for i in range(1, 13)])
        values = pd.DataFrame(100.0, index=months, columns=symbols)
        values.loc["20201028", "510300.SH"] = 80.0
        before = states(values, ["20201028"])
        extended = pd.concat([values, pd.DataFrame(1000.0, index=["20210129"], columns=symbols)])
        after = states(extended, ["20201028"])
        self.assertEqual(before, after)

    def test_rejected_month_breaks_confirmation(self):
        base = {"20200131": {"510300.SH": 0.5}, "20200228": {}, "20200331": {"510300.SH": 0.5}}
        state = {
            "20200131": {"c1": False, "c2": False, "below_market": True},
            "20200331": {"c1": False, "c2": False, "below_market": True},
        }
        policy, exits = overlay(base, state, "C3", {"20200228"})
        self.assertEqual(policy["20200331"], base["20200331"])
        self.assertEqual(exits, [])

    def test_exposure_frame_classifies_stock_bond_gold_and_cash(self):
        daily = pd.DataFrame({'wealth': [100, 100], 'cash': [100, 40]}, index=['first', 'next'])
        holdings = pd.DataFrame({'day': ['next'] * 4,
                                 'symbol': ['600000.SH', '518880.SH', '511010.SH', '510300.SH'],
                                 'value': [10, 20, 30, 0]})
        frame = exposure_frame(daily, holdings)
        self.assertEqual(frame.columns.tolist(), ['stock', 'gold', 'bond', 'cash'])
        self.assertTrue((frame.sum(axis=1) - 1).abs().max() <= 1e-9)
        self.assertEqual(exposures(daily, holdings), dict(stock_exposure=.1, gold_exposure=.2,
                                                          bond_exposure=.3, cash_exposure=.4))

    def test_exposure_frame_rejects_unknown_symbol(self):
        daily = pd.DataFrame({'wealth': [100, 100], 'cash': [100, 40]}, index=['first', 'next'])
        holdings = pd.DataFrame({'day': ['next'], 'symbol': ['UNKNOWN'], 'value': [60]})
        with self.assertRaises(ValueError):
            exposure_frame(daily, holdings)


if __name__ == "__main__":
    unittest.main()
