import unittest

import pandas as pd

from . import index_events


def events():
    return pd.DataFrame([
        {
            "event_id": "e1", "published_at": "2024-02-06T18:00:00+08:00",
            "effective_at": "2024-02-06T00:00:00+08:00", "instrument": "510300.SH",
            "action": "buy", "amount": 100.0, "source": "exchange", "source_ref": "ref-e1",
        },
        {
            "event_id": "e2", "published_at": "2024-02-07T09:00:00+08:00",
            "effective_at": "2024-02-07T00:00:00+08:00", "instrument": "510300.SH",
            "action": "buy", "amount": 200.0, "source": "exchange", "source_ref": "ref-e2",
        },
    ])


class IndexEventsTest(unittest.TestCase):
    def test_future_disclosure_is_excluded(self):
        visible = index_events.latest_public(events(), "2024-02-06T20:00:00+08:00")
        self.assertEqual(visible.event_id.tolist(), ["e1"])

    def test_naive_timestamp_fails_closed(self):
        frame = events()
        frame.loc[0, "published_at"] = "2024-02-06 18:00:00"
        with self.assertRaises(ValueError):
            index_events.validate(frame)

    def test_duplicate_event_fails_closed(self):
        frame = pd.concat([events(), events().iloc[[0]]], ignore_index=True)
        with self.assertRaises(ValueError):
            index_events.validate(frame)

    def test_unknown_instrument_fails_closed(self):
        frame = events()
        frame.loc[0, "instrument"] = "999999.SH"
        with self.assertRaises(ValueError):
            index_events.validate(frame)


if __name__ == "__main__":
    unittest.main()
