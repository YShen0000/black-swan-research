import unittest

import pandas as pd

from . import identity_gate


class IdentityGateTest(unittest.TestCase):
    def test_code_change_is_not_automatically_merged(self):
        timeline = pd.DataFrame([{
            "old_code": "000001", "new_code": "000002", "new_code_start": "20200102",
            "old_last_trade_dt": "20200101", "new_first_trade_dt": "20200102", "market": "SZ",
        }])
        announcements = pd.DataFrame([{
            "stock_code": "000001.SZ", "announcement_time": "2020-01-01 00:00:00",
            "announcement_title": "变更证券代码公告", "url_hash": "x",
        }])
        row = identity_gate.build(timeline, announcements, (("000001", "000002"),)).iloc[0]
        self.assertEqual(row.status, "code_only")
        self.assertFalse(row.mapping_allowed)
        self.assertIsNone(identity_gate.visible_symbol(row.to_dict(), "20200103"))

    def test_verified_mapping_is_visible_only_after_available_at(self):
        row = {"status": "verified", "mapping_allowed": True, "available_at": "20200103",
               "old_code": "000001", "new_code": "000002"}
        self.assertEqual(identity_gate.visible_symbol(row, "20200102"), "000001")
        self.assertEqual(identity_gate.visible_symbol(row, "20200103"), "000002")


if __name__ == "__main__":
    unittest.main()
