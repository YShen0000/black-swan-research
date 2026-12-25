import json
import tempfile
import unittest
from pathlib import Path

from .route_b_gate import evaluate


class RouteBGateTest(unittest.TestCase):
    def test_current_snapshot_is_fail_closed(self):
        report = evaluate()
        self.assertFalse(report["allowed"])
        self.assertIn("available_at", " ".join(report["reasons"]))
        self.assertIn("CN43 decision is", " ".join(report["reasons"]))

    def test_all_four_audits_are_required(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            payloads = {
                "identity": {"events_without_available_at": 0, "canonical_mapping_rows": 1},
                "identity_gate": {"sample_pairs": 1, "verified": 1, "mapping_allowed": 1},
                "cn43": {"status": "passed", "warn_rows": 0, "large_rows": 0},
                "cn44": {"status": "passed", "missing_prior_price": 0, "affected_events": 0},
            }
            paths = {}
            for name, payload in payloads.items():
                path = root / f"{name}.json"
                path.write_text(json.dumps(payload), encoding="utf8")
                paths[name] = path
            self.assertTrue(evaluate(paths)["allowed"])
            paths["cn44"].unlink()
            self.assertFalse(evaluate(paths)["allowed"])


if __name__ == "__main__":
    unittest.main()
