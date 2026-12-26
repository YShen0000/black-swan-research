import unittest

from .route_b_holder_contract import summarize


class HolderContractTest(unittest.TestCase):
    def test_company_snapshot_and_public_holder_rows_are_not_entitlement(self):
        changes = {
            "code": 200,
            "message": "success",
            "data": {
                "items": [{
                    "trade_code": "600518.SH",
                    "holder_name": "公开股东",
                    "change_start_date": "2023-12-16",
                    "announcement_date": "2023-12-16",
                }],
                "total_items": 1,
                "total_pages": 1,
            },
        }
        shares = {
            "code": 200,
            "message": "success",
            "data": {
                "items": [{
                    "stock_code": "600518.SH",
                    "publish_date": 20211210,
                    "end_date": 20211216,
                    "totshare_num": "13863866690",
                }],
                "total_items": 1,
                "total_pages": 1,
            },
        }
        report = summarize(changes, shares)
        self.assertEqual(report["holder_entitlement_fields"], [])
        self.assertEqual(report["company_snapshot_fields"], ["end_date", "publish_date", "totshare_num"])
        self.assertFalse(report["admission"])


if __name__ == "__main__":
    unittest.main()
