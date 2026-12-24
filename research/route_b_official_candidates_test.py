import unittest

import pandas as pd

from .route_b_official_candidates import candidates


class RouteBOfficialCandidatesTest(unittest.TestCase):
    def test_nearby_url_is_candidate_not_entitlement(self):
        large = pd.DataFrame([{"symbol": "600518.SH", "day": 20211215}])
        dividends = pd.DataFrame([{
            "symbol": "600518", "exchange": "SH", "ann_date": "2021-12-10",
            "ann_url": "https://static.sse.com.cn/test.pdf",
        }])
        result = candidates(large, dividends, window_days=14)
        self.assertTrue(bool(result.iloc[0].candidate))
        self.assertEqual(int(result.iloc[0].days_from_event), 5)
        self.assertNotIn("available_at", result.columns)

    def test_distant_url_is_not_selected(self):
        large = pd.DataFrame([{"symbol": "600518.SH", "day": 20211215}])
        dividends = pd.DataFrame([{
            "symbol": "600518", "exchange": "SH", "ann_date": "2020-12-10",
            "ann_url": "https://static.sse.com.cn/test.pdf",
        }])
        result = candidates(large, dividends, window_days=14)
        self.assertFalse(bool(result.iloc[0].candidate))


if __name__ == "__main__":
    unittest.main()
