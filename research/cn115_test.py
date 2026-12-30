import unittest

import numpy as np
import pandas as pd

from . import cn115


class CN115Test(unittest.TestCase):
    def test_exposure_matched_plan_uses_only_previous_day_exposure(self):
        days = ["20200131", "20200203", "20200228", "20200302"]
        signals = {days[1]: {"unused": 1.0}, days[3]: {"unused": 1.0}}
        exposure = pd.Series({days[0]: 0.6, days[1]: 0.2, days[2]: 0.8})

        plan = cn115._exposure_matched_plan(signals, exposure, days)

        self.assertEqual(set(plan[days[1]]), set(cn115.ASSETS))
        self.assertTrue(all(np.isclose(value, 0.6 / 6) for value in plan[days[1]].values()))
        self.assertEqual(set(plan[days[3]]), set(cn115.ASSETS))
        self.assertTrue(all(np.isclose(value, 0.8 / 6) for value in plan[days[3]].values()))
        altered = exposure.copy()
        altered[days[3]] = 1.0
        self.assertEqual(plan, cn115._exposure_matched_plan(signals, altered, days))

        altered[days[2]] = 0.1
        changed = cn115._exposure_matched_plan(signals, altered, days)
        self.assertEqual(changed[days[1]], plan[days[1]])
        self.assertNotEqual(changed[days[3]], plan[days[3]])

    def test_future_exposure_suffix_does_not_change_prior_targets(self):
        days = ["20200131", "20200203", "20200228", "20200302"]
        signals = {days[1]: {"unused": 1.0}, days[3]: {"unused": 1.0}}
        exposure = pd.Series({days[0]: 0.6, days[1]: 0.2, days[2]: 0.8})

        baseline = cn115._exposure_matched_plan(signals, exposure, days)
        altered = exposure.copy()
        altered.loc[days[1]:] = 0.0

        changed = cn115._exposure_matched_plan(signals, altered, days)

        self.assertEqual(changed[days[1]], baseline[days[1]])
        self.assertNotEqual(changed[days[3]], baseline[days[3]])

    def test_daily_exposure_records_cash_and_asset_exposure(self):
        days = ["20200102"]
        daily = pd.DataFrame({"wealth": [10000.0], "cash": [4000.0]}, index=days)
        holdings = pd.DataFrame([
            {"day": days[0], "symbol": cn115.ASSETS[0], "qty": 100,
             "price": 60.0, "value": 6000.0, "stale": False, "st": False},
        ])

        result = cn115.daily_exposure(daily, holdings).iloc[0]

        self.assertAlmostEqual(result["cash_exposure"], 0.4)
        self.assertAlmostEqual(result["noncash_exposure"], 0.6)
        self.assertAlmostEqual(result[f"exposure_{cn115.ASSETS[0]}"], 0.6)

    def test_daily_attribution_reconciles_to_wealth_change(self):
        days = ["20200102", "20200103", "20200106"]
        panel = pd.DataFrame({
            "day": days,
            "symbol": [cn115.ASSETS[0]] * len(days),
            "dividend": [0.0, 0.0, 0.0],
        }).set_index(["day", "symbol"])
        daily = pd.DataFrame({"wealth": [10000.0, 9999.0, 10099.0],
                              "cash": [10000.0, -1.0, -1.0]}, index=days)
        holdings = pd.DataFrame([
            {"day": days[1], "symbol": cn115.ASSETS[0], "qty": 100,
             "price": 10.0, "value": 1000.0, "stale": False, "st": False},
            {"day": days[2], "symbol": cn115.ASSETS[0], "qty": 100,
             "price": 11.0, "value": 1100.0, "stale": False, "st": False},
        ])
        orders = pd.DataFrame([{
            "day": days[1], "symbol": cn115.ASSETS[0], "qty": 100,
            "price": 10.0, "cost": 1.0,
        }])

        result = cn115._daily_attribution(panel, daily, holdings, orders)
        totals = result.groupby("day")["pnl"].sum()

        self.assertTrue(np.allclose(totals.reindex(days, fill_value=0.0),
                                    daily.wealth.diff().fillna(0.0)))


if __name__ == "__main__":
    unittest.main()
