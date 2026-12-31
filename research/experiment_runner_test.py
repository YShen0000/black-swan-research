import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import experiment_runner


class ExperimentRunnerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "input.csv").write_text("day,value\n20261230,1\n", encoding="utf8")
        self.registry = self.root / "experiments.json"
        self.runs = self.root / "runs"
        self.current_commit = "a" * 40

    def tearDown(self):
        self.temp.cleanup()

    def make_registry(self, **changes):
        record = {
            "id": "TEST1",
            "branch": "core",
            "status": "candidate",
            "depends_on": [],
            "data_snapshot": "fixture snapshot",
            "capital_profiles": ["10000", "100000", "1000000"],
            "cost_scenarios": ["base"],
            "source_commit": self.current_commit,
            "development_end": "2026-12-30",
            "acceptance_gate": {name: True for name in experiment_runner.gates.COMMON_GATES},
            "runner": {
                "module": "fixture",
                "args": ["--output", "{run_dir}/result.txt"],
                "outputs": ["{run_dir}/result.txt"],
                "data_files": ["input.csv"],
                "required_gates": list(experiment_runner.gates.COMMON_GATES),
            },
        }
        record.update(changes)
        self.registry.write_text(json.dumps({"schema_version": 1, "experiments": [record]}), encoding="utf8")

    def fake_run(self, command, **kwargs):
        output = Path(command[command.index("--output") + 1])
        output.write_text("ok\n", encoding="utf8")
        return type("Completed", (), {"returncode": 0, "stdout": "done", "stderr": ""})()

    def test_run_is_immutable_and_idempotent(self):
        self.make_registry()
        with patch.object(experiment_runner, "_git_state", return_value=(self.current_commit, False)), \
                patch.object(experiment_runner.subprocess, "run", side_effect=self.fake_run) as execute:
            first = experiment_runner.run_experiment("TEST1", registry_path=self.registry,
                                                    root=self.root, runs_dir=self.runs)
            second = experiment_runner.run_experiment("TEST1", registry_path=self.registry,
                                                     root=self.root, runs_dir=self.runs)
        self.assertFalse(first["reused"])
        self.assertTrue(second["reused"])
        self.assertEqual(execute.call_count, 1)
        self.assertEqual(experiment_runner.verify_manifest(Path(first["manifest_path"]))["status"], "completed")

    def test_gate_failure_is_fail_closed(self):
        self.make_registry(acceptance_gate={name: False for name in experiment_runner.gates.COMMON_GATES})
        with patch.object(experiment_runner, "_git_state", return_value=(self.current_commit, False)), \
                patch.object(experiment_runner.subprocess, "run") as execute:
            with self.assertRaises(experiment_runner.RunnerError):
                experiment_runner.run_experiment("TEST1", registry_path=self.registry,
                                                root=self.root, runs_dir=self.runs)
        execute.assert_not_called()

    def test_command_failure_is_recorded(self):
        self.make_registry()

        def failed(command, **kwargs):
            return type("Completed", (), {"returncode": 2, "stdout": "", "stderr": "bad"})()

        with patch.object(experiment_runner, "_git_state", return_value=(self.current_commit, False)), \
                patch.object(experiment_runner.subprocess, "run", side_effect=failed):
            with self.assertRaises(experiment_runner.RunnerError):
                experiment_runner.run_experiment("TEST1", registry_path=self.registry,
                                                root=self.root, runs_dir=self.runs)
        manifests = list(self.runs.glob("*/**/run_manifest.json"))
        self.assertEqual(len(manifests), 1)
        self.assertEqual(json.loads(manifests[0].read_text())["status"], "failed")

    def test_tampered_artifact_and_missing_hash_are_rejected(self):
        self.make_registry()
        with patch.object(experiment_runner, "_git_state", return_value=(self.current_commit, False)), \
                patch.object(experiment_runner.subprocess, "run", side_effect=self.fake_run):
            result = experiment_runner.run_experiment("TEST1", registry_path=self.registry,
                                                     root=self.root, runs_dir=self.runs)
        manifest_path = Path(result["manifest_path"])
        artifact = self.root / result["artifacts"][0]["path"]
        artifact.write_text("tampered\n", encoding="utf8")
        with self.assertRaises(experiment_runner.RunnerError):
            experiment_runner.verify_manifest(manifest_path)
        artifact.write_text("ok\n", encoding="utf8")
        payload = json.loads(manifest_path.read_text())
        payload["artifacts"][0].pop("sha256")
        manifest_path.write_text(json.dumps(payload), encoding="utf8")
        with self.assertRaises(experiment_runner.RunnerError):
            experiment_runner.verify_manifest(manifest_path)

    def test_future_returns_flag_is_rejected(self):
        self.make_registry()
        with patch.object(experiment_runner, "_git_state", return_value=(self.current_commit, False)), \
                patch.object(experiment_runner.subprocess, "run", side_effect=self.fake_run):
            result = experiment_runner.run_experiment("TEST1", registry_path=self.registry,
                                                     root=self.root, runs_dir=self.runs)
        path = Path(result["manifest_path"])
        payload = json.loads(path.read_text())
        payload["future_returns_recorded"] = True
        payload["manifest_sha256"] = experiment_runner._json_digest(experiment_runner._manifest_payload(payload))
        path.write_text(json.dumps(payload), encoding="utf8")
        with self.assertRaises(experiment_runner.RunnerError):
            experiment_runner.verify_manifest(path)

    def test_plan_is_read_only_and_reports_ready_experiment(self):
        self.make_registry()
        with patch.object(experiment_runner, "_git_state", return_value=(self.current_commit, False)):
            result = experiment_runner.plan(registry_path=self.registry, root=self.root, runs_dir=self.runs)
        self.assertEqual(result["ready"], 1)
        self.assertEqual(result["blocked"], 0)
        self.assertTrue(result["experiments"][0]["runnable"])
        self.assertEqual(result["experiments"][0]["action"], "run")
        self.assertFalse(self.runs.exists())

    def test_plan_keeps_gate_blocked_without_running(self):
        self.make_registry(acceptance_gate={name: False for name in experiment_runner.gates.COMMON_GATES})
        with patch.object(experiment_runner, "_git_state", return_value=(self.current_commit, False)):
            result = experiment_runner.plan(registry_path=self.registry, root=self.root, runs_dir=self.runs)
        self.assertEqual(result["ready"], 0)
        self.assertEqual(result["blocked"], 1)
        self.assertIn("has not passed", result["experiments"][0]["reason"])
        self.assertFalse(self.runs.exists())

    def test_plan_run_id_is_stable_across_control_only_descendants(self):
        self.make_registry()
        with patch.object(experiment_runner, "_git_state", side_effect=[(self.current_commit, False),
                                                                          ("b" * 40, False)]), \
                patch.object(experiment_runner, "_source_matches", return_value=True):
            first = experiment_runner.plan(registry_path=self.registry, root=self.root, runs_dir=self.runs)
            second = experiment_runner.plan(registry_path=self.registry, root=self.root, runs_dir=self.runs)
        self.assertEqual(first["experiments"][0]["run_id"], second["experiments"][0]["run_id"])

    def test_metadata_only_descendants_allow_runner_source_pin(self):
        result = type("Result", (), {"stdout": "research/PROGRAM.md\nresearch/ROADMAP.md\nresearch/CN117.md\n"})()
        with patch.object(experiment_runner.subprocess, "run", return_value=result):
            self.assertTrue(experiment_runner._source_matches(
                self.root, self.current_commit, "b" * 40))

    def test_code_descendant_does_not_allow_runner_source_pin(self):
        result = type("Result", (), {"stdout": "research/cn_a1.py\n"})()
        with patch.object(experiment_runner.subprocess, "run", return_value=result):
            self.assertFalse(experiment_runner._source_matches(
                self.root, self.current_commit, "b" * 40))

    def test_dashboard_descendant_does_not_block_runner_source_pin(self):
        result = type("Result", (), {"stdout": "research/studio.py\nresearch/studio.html\n"})()
        with patch.object(experiment_runner.subprocess, "run", return_value=result):
            self.assertTrue(experiment_runner._source_matches(
                self.root, self.current_commit, "b" * 40))


if __name__ == "__main__":
    unittest.main()
