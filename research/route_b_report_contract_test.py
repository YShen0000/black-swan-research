import unittest

from .route_b_report_contract import probe


class FakeAPI:
    def report_announcement_list(self, **kwargs):
        if "stock_code" in kwargs:
            return {"data": {"records": []}, "total": 0}
        return {"data": {"records": [
            {"stock_code": "149783", "announcement_time": "2026-07-14 23:58:27"},
            {"stock_code": "300894", "announcement_time": "2026-07-14 23:56:27"},
        ], "total": 2129}}


class ReportContractTest(unittest.TestCase):
    def test_unknown_filter_names_are_not_admitted(self):
        report = probe(FakeAPI())
        self.assertEqual(report["sdk_documented_params"], ["date", "stock_code", "page", "page_size"])
        rows = {item["variant"]: item for item in report["variants"]}
        self.assertEqual(rows["stock_code"]["rows"], 0)
        self.assertEqual(rows["sec_code"]["target_rows"], 0)
        self.assertEqual(rows["trade_code"]["target_rows"], 0)
        self.assertFalse(report["server_filter_contract"])
        self.assertEqual(report["available_at_rows"], 0)
        self.assertFalse(report["admission"])

    def test_date_is_checked_but_not_promoted_to_available_at(self):
        report = probe(FakeAPI())
        for row in report["variants"]:
            if row["variant"] != "stock_code":
                self.assertTrue(row["date_respected"])
        self.assertFalse(report["admission"])


if __name__ == "__main__":
    unittest.main()
