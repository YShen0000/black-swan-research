import json
import tempfile
import unittest
from pathlib import Path

from . import catalog


class CatalogTest(unittest.TestCase):
    def test_valid_snapshot_uses_manifest_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "cache" / "20261215"
            folder.mkdir(parents=True)
            (folder / "cn01.parquet").write_bytes(b"panel")
            (folder / "limits.parquet").write_bytes(b"limits")
            (folder / "recent_halts.json").write_text("{}", encoding="utf8")
            panel_hash = catalog.digest(folder / "cn01.parquet")
            (folder / "cn01.json").write_text(json.dumps({
                "end": "20261215", "calendar": ["20261214", "20261215"],
                "stocks": 2, "rows": 4, "sha256": panel_hash, "st": {}
            }), encoding="utf8")
            result = catalog.inspect("20261215", root=root, expected={})
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["manifest"]["calendar_days"], 2)
            self.assertEqual(result["freshness"]["mode"], "frozen")
            self.assertEqual(result["freshness"]["snapshot_end"], "20261215")
            self.assertIn("lag_days", result["freshness"])

    def test_hash_and_manifest_errors_are_explicit(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "cache" / "20261215"
            folder.mkdir(parents=True)
            (folder / "cn01.parquet").write_bytes(b"panel")
            (folder / "limits.parquet").write_bytes(b"limits")
            (folder / "recent_halts.json").write_text("[]", encoding="utf8")
            (folder / "cn01.json").write_text(json.dumps({
                "end": "20261214", "calendar": ["20261215", "20261215"],
                "stocks": 0, "rows": 0, "sha256": "wrong", "st": {}
            }), encoding="utf8")
            result = catalog.inspect("20261215", root=root, expected={})
            self.assertEqual(result["status"], "invalid")
            self.assertIn("manifest sha256 does not match cn01.parquet", result["errors"])
            self.assertIn("manifest end does not match snapshot directory", result["errors"])
            self.assertIn("recent_halts.json must be an object", result["errors"])


if __name__ == "__main__":
    unittest.main()
