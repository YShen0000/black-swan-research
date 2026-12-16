import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import forward, studio
from .provenance import SCHEMA_VERSION, artifact_hashes, build_manifest, run_settings, snapshot_inputs


class ProvenanceTest(unittest.TestCase):
    def test_hashes_and_manifest_are_json_safe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "cache" / "20261215"
            folder.mkdir(parents=True)
            (folder / "input.json").write_text("{}", encoding="utf8")
            inputs = snapshot_inputs({"input.json": "44136fa355b3678a1146ad16f7e8649e"}, folder, root)
            outputs = artifact_hashes({"result": folder / "input.json"}, root)
            job = {
                "id": "a" * 32, "created": "2026-12-16T00:00:00+08:00", "version": "v",
                "registry_hash": "r", "parent": "CN21", "branch_id": "trend",
                "registry_status": "registered", "title": "test", "selected": ["DS"],
                "blend": {"V": 50, "DS": 50}, "snapshot": {"input.json": "expected"}, **run_settings(),
            }
            manifest = build_manifest(job=job, status="done", started=job["created"],
                                      finished=job["created"], inputs=inputs, outputs=outputs)
            json.dumps(manifest, ensure_ascii=False, allow_nan=False)
            self.assertEqual(manifest["schema_version"], SCHEMA_VERSION)
            self.assertNotIn('title', manifest['configuration'])
            self.assertEqual(manifest["outputs"]["result"]["path"], "cache/20261215/input.json")

    def test_locked_etf_sources_still_match(self):
        self.assertEqual(forward.fingerprint(), forward.digest(forward.LOCK))

    def test_lock_diagnostic_rejects_changed_input_or_results(self):
        archived = {'sources': {'CN14.lock.json': 'old', 'prices': 'fixed'}, 'value': 1}
        report = {'sources': {'CN14.lock.json': 'new', 'prices': 'fixed'}, 'value': 1}
        self.assertTrue(studio.lock_only_difference(report, [], archived))
        self.assertFalse(studio.lock_only_difference(dict(report, value=2), [], archived))
        report['sources']['prices'] = 'changed'
        self.assertFalse(studio.lock_only_difference(report, [], archived))

    def test_missing_input_and_interrupted_queue_are_not_successes(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(studio, 'ROOT', Path(folder)), \
                patch.object(studio, 'STORE', Path(folder)/'studio'), patch.object(studio.POOL, 'submit'), \
                patch.object(studio, 'SERVER_BRANCHES', [{'id': 'core', 'evidence': ['CN23']}]), \
                patch.object(studio.lab, 'experiment') as experiment:
            for interrupted in (True, False):
                job = studio.submit(dict(parent='CN23', title='test', selected=['DS'], blend={}))
                if interrupted:
                    studio.finish(job, 'interrupted')
                else:
                    studio.execute(job)
                path = studio.STORE/'runs'/job['id']/'manifest.json'
                manifest = json.loads(path.read_text())
                self.assertEqual(studio.digest(path), job['manifest_hash'])
                self.assertEqual(manifest['status'], 'failed')
                self.assertEqual(manifest['finished'], job['finished'])
                self.assertFalse(manifest['outputs'])
                if interrupted:
                    self.assertIsNone(manifest['started'])
                else:
                    self.assertIsNone(manifest['data']['inputs']['cn01.json']['sha256'])
            experiment.assert_not_called()


if __name__ == "__main__":
    unittest.main()
