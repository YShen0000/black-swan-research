import unittest

import pandas as pd

from .events import EVENT_COLUMNS, build_events


class EventTableTest(unittest.TestCase):
    def test_builds_targets_orders_fills_rejects_and_valuations(self):
        result = {"plans": {"V": {"20200131": {"510300.SH": 0.5}, "20200228": {}, "20200331": {}}},
                  "rejected": ["20200228"]}
        trades = pd.DataFrame([{
            "key": "V", "capital": 10000, "scenario": "base", "signal": "20200131",
            "day": "20200203", "symbol": "510300.SH", "requested": 100,
            "qty": 100, "price": 4.0, "cost": 1.0, "status": "filled", "limit_source": "ftshare",
        }, {
            "key": "V", "capital": 10000, "scenario": "base", "signal": "20200131",
            "day": "20200203", "symbol": "518880.SH", "requested": 100,
            "qty": 0, "price": 3.0, "cost": 0.0, "status": "limit", "limit_source": "ftshare",
        }])
        cash = pd.DataFrame([
            ("20200131", 10000., 10000., 0.), ("20200203", 10000., 9599., 0.),
            ("20200204", 9599., 9604., 5.), ("20200205", 9604., 9604., 0.),
        ], columns=['day', 'opening_cash', 'cash', 'dividends']).assign(
            key='V', capital=10000, scenario='base', wealth=10000., stale=0, deferred=0)
        events = build_events(result, trades, cash)
        self.assertEqual(list(events.columns), EVENT_COLUMNS)
        self.assertEqual(set(events.event_type), {"target", "order", "fill", "reject", "valuation"})
        self.assertEqual(int(events.loc[events.event_type.eq("fill"), "filled_qty"].iloc[0]), 100)
        self.assertEqual(int(events.loc[events.event_type.eq("reject"), "filled_qty"].iloc[0]), 0)
        self.assertTrue(events.event_id.is_unique)
        self.assertTrue(events.event_day.is_monotonic_increasing)
        self.assertEqual(events.cost.sum(), 1.)
        self.assertEqual(events.dividends.sum(), 5.)
        self.assertEqual(events.filled_qty.sum(), 100)
        self.assertEqual(events.loc[events.symbol.eq('CASH'), 'target_weight'].tolist(), [.5, 1., 1.])
        self.assertEqual(events.loc[events.status.eq('missing_window'), 'event_day'].tolist(), ['20200228'])
        with self.assertRaisesRegex(ValueError, 'non-causal'):
            build_events(result, trades.assign(signal='20200203'), cash)
        cash.loc[3, 'dividends'] = 5.
        with self.assertRaisesRegex(ValueError, 'cash flows'):
            build_events(result, trades, cash)


if __name__ == "__main__":
    unittest.main()
