import unittest

from .route_b_ftshare_contract import probe


class FakeAPI:
    def market_announcements(self, **kwargs):
        return {"data": {"records": [{
            "stock_code": "600518.SH",
            "announcement_time": "2021-12-14 00:00:00",
            "url_hash": "hash-1",
        }]}}

    def stock_announcements(self, **kwargs):
        return {"data": {"records": [{
            "stock_code": "600518.SH",
            "announcement_time": "2026-12-19 00:00:00",
            "url_hash": "hash-2",
        }]}}

    def stock_announcements_download(self, url_hash, save_dir):
        raise RuntimeError("file unavailable")


class ContractProbeTest(unittest.TestCase):
    def test_never_admits_date_only_or_out_of_window_response(self):
        report = probe(FakeAPI())
        self.assertEqual(report["market_announcements"]["timestamp_precision"], "date_only")
        self.assertTrue(report["market_announcements"]["window_respected"])
        self.assertFalse(report["stock_announcements"]["window_respected"])
        self.assertEqual(report["available_at_rows"], 0)
        self.assertFalse(report["admission"])

    def test_body_failure_is_recorded_without_imputation(self):
        report = probe(FakeAPI(), download_body=True)
        self.assertEqual(report["body"]["status"], "unavailable")
        self.assertEqual(report["holder_entitlement_rows"], 0)
        self.assertFalse(report["admission"])


if __name__ == "__main__":
    unittest.main()
