import io
import json
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from . import route_b_visibility as visibility


class Response:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, _limit):
        return self.body


class RouteBVisibilityTest(unittest.TestCase):
    def test_probe_records_archive_capture_without_available_at(self):
        payload = [[*visibility.FIELDS], ["20211228120000", "https://example", "application/pdf", "200", "abc", "10"]]

        def opener(request, timeout):
            self.assertIn("web.archive.org/cdx/search/cdx", request.full_url)
            self.assertEqual(timeout, 30)
            return Response(json.dumps(payload).encode())

        row = visibility.probe_url("https://disc.static.szse.cn/a.pdf", opener=opener)
        self.assertEqual(row["status"], "capture_found")
        self.assertEqual(row["earliest_capture_at"], "20211228120000")
        self.assertIsNone(row["available_at"])

    def test_run_only_uses_verified_pdfs_and_keeps_no_capture_as_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            input_path = root / "verified.csv"
            pd.DataFrame([
                {"ann_url": "https://disc.static.szse.cn/a.pdf", "status": "verified_pdf", "body_sha256": "a"},
                {"ann_url": "https://disc.static.szse.cn/b.pdf", "status": "unresolved", "body_sha256": "b"},
            ]).to_csv(input_path, index=False)

            def opener(request, timeout):
                return Response(b"[]")

            report = visibility.run(input_path, root / "out", opener=opener)
            self.assertEqual(report["rows"], 1)
            self.assertEqual(report["no_capture"], 1)
            self.assertEqual(report["available_at_rows"], 0)
            self.assertEqual(len(json.loads((root / "out" / "visibility.json").read_text())), 1)


if __name__ == "__main__":
    unittest.main()
