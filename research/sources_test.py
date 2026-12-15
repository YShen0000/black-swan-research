import json
import tempfile
import unittest
from pathlib import Path

from . import sources


class SourcesTest(unittest.TestCase):
    def test_inventory_reports_missing_files(self):
        with tempfile.TemporaryDirectory() as temp:
            result = sources.inspect(factor_repo=Path(temp))
            self.assertEqual(result["status"], "incomplete")
            self.assertEqual(len(result["missing"]), len(sources.FACTOR_FILES))

    def test_inventory_extracts_registry_and_quality(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            registry = root / "factorlab/factor_registry.json"
            quality = root / "out/data_processing/20261004T054705Z_c9a3ab3e/quality.json"
            registry.parent.mkdir(parents=True)
            quality.parent.mkdir(parents=True)
            registry.write_text(json.dumps([{"id": "X"}]), encoding="utf8")
            quality.write_text(json.dumps({"status": "passed"}), encoding="utf8")
            result = sources.inspect(factor_repo=root)
            self.assertEqual(result["factor_registry_items"], 1)
            self.assertEqual(result["sample_quality_status"], "passed")


if __name__ == "__main__":
    unittest.main()
