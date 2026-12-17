import unittest

import pandas as pd

from . import index_track, paper_index


class PaperIndexTest(unittest.TestCase):
    def test_b_is_always_full_index(self):
        data = pd.DataFrame({"price": [100.0] * 260},
                            index=[f"2020{day:04d}" for day in range(1, 261)])
        self.assertEqual(paper_index.weights(data, data.index[-1], "B"), {index_track.INDEX: 1.0})

    def test_s_does_not_activate_before_pressure_event(self):
        index = pd.date_range("2020-01-01", periods=260, freq="D").strftime("%Y%m%d")
        data = pd.DataFrame({"price": 100.0}, index=index)
        self.assertEqual(paper_index.weights(data, index[-1], "S"), {})

    def test_target_policy_rejects_unknown_variant(self):
        data = pd.DataFrame({"price": [100.0] * 260},
                            index=[f"2020{day:04d}" for day in range(1, 261)])
        with self.assertRaises(ValueError):
            paper_index.weights(data, data.index[-1], "unknown")


if __name__ == "__main__":
    unittest.main()
