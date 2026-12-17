import unittest

import pandas as pd

from . import index_t, paper_index


def event(action: str, published: str) -> pd.DataFrame:
    return pd.DataFrame([{
        "event_id": "e1",
        "published_at": f"{published}T15:00:00+08:00",
        "effective_at": f"{published}T15:00:00+08:00",
        "instrument": index_t.index_track.INDEX,
        "action": action,
        "amount": 0,
        "source": "test",
        "source_ref": "test:e1",
    }])


class IndexTTest(unittest.TestCase):
    def test_future_event_does_not_activate(self):
        calendar = ["20240102", "20240103"]
        frame = pd.DataFrame({"price": [100.0, 100.0]}, index=calendar)
        self.assertEqual(index_t.plan(frame, calendar, event("buy", "20240103")), {})

    def test_public_buy_activates_core_after_history_is_ready(self):
        calendar = pd.date_range("2023-01-01", periods=220, freq="D").strftime("%Y%m%d").tolist()
        frame = pd.DataFrame({"price": 100.0}, index=calendar)
        targets = index_t.plan(frame, calendar, event("buy", calendar[0]))
        self.assertEqual(targets[calendar[-1]], {index_t.index_track.INDEX: 0.5})

    def test_paper_nt_requires_events(self):
        data = pd.DataFrame({"price": [100.0] * 260},
                            index=pd.date_range("2020-01-01", periods=260, freq="D").strftime("%Y%m%d"))
        with self.assertRaises(ValueError):
            paper_index.weights(data, data.index[-1], "NT")


if __name__ == "__main__":
    unittest.main()
