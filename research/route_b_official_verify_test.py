import io
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from .route_b_official_verify import verify, verify_url


class Response:
    def __init__(self, body=b"%PDF-1.7 test", status=200, url="https://static.sse.com.cn/test.pdf"):
        self.body = io.BytesIO(body)
        self.status = status
        self.url = url
        self.headers = {"Content-Type": "application/pdf"}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, size=-1):
        return self.body.read(size)


class RouteBOfficialVerifyTest(unittest.TestCase):
    def test_allowlisted_pdf_is_hashed_but_not_admitted(self):
        result = verify_url("https://static.sse.com.cn/test.pdf", opener=lambda *_args, **_kwargs: Response())
        self.assertEqual(result["status"], "verified_pdf")
        self.assertTrue(result["is_pdf"])
        self.assertTrue(result["body_sha256"])
        self.assertNotIn("available_at", result)

    def test_verified_pdf_can_be_archived_by_content_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            result = verify_url("https://static.sse.com.cn/test.pdf", opener=lambda *_args, **_kwargs: Response(),
                               body_dir=Path(folder))
            path = Path(result["body_path"])
            self.assertTrue(path.is_file())
            self.assertEqual(path.name, result["body_sha256"] + ".pdf")
            self.assertEqual(path.read_bytes(), b"%PDF-1.7 test")

    def test_non_allowlisted_url_is_rejected_without_request(self):
        called = []
        result = verify_url("https://example.com/test.pdf", opener=lambda *_args, **_kwargs: called.append(True))
        self.assertEqual(result["status"], "rejected")
        self.assertFalse(called)

    def test_non_candidates_are_not_requested(self):
        called = []
        detail = pd.DataFrame([{"ann_url": "", "candidate": False}])
        result = verify(detail, opener=lambda *_args, **_kwargs: called.append(True))
        self.assertEqual(result.iloc[0].status, "not_candidate")
        self.assertFalse(called)


if __name__ == "__main__":
    unittest.main()
