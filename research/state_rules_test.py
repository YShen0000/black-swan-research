import unittest

import pandas as pd

from .state_rules import KEYS, STOCK_ETFS, overlay, states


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


if __name__ == "__main__":
    unittest.main()
