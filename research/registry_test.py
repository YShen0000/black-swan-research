import unittest

from . import gates, registry


class RegistryTest(unittest.TestCase):
    def test_repository_registry_is_valid(self):
        data = registry.load()
        self.assertEqual([], registry.validate(data))

    def test_dependency_cycle_is_rejected(self):
        data = {"schema_version": 1, "experiments": [
            {"id": "A", "branch": "core", "status": "audited", "route_refs": [],
             "plan_file": None, "result_file": None, "depends_on": ["B"],
             "data_snapshot": "x", "source_commit": "working-tree", "development_end": "x",
             "evaluation_window": "x", "capital_profiles": ["10000"], "cost_scenarios": ["x"],
             "primary_baseline": "x", "acceptance_gate": {"data": True}, "decision": "x",
             "next_action": "x", "stop_condition": "x"},
            {"id": "B", "branch": "core", "status": "audited", "route_refs": [],
             "plan_file": None, "result_file": None, "depends_on": ["A"],
             "data_snapshot": "x", "source_commit": "working-tree", "development_end": "x",
             "evaluation_window": "x", "capital_profiles": ["10000"], "cost_scenarios": ["x"],
             "primary_baseline": "x", "acceptance_gate": {"data": True}, "decision": "x",
             "next_action": "x", "stop_condition": "x"},
        ]}
        self.assertTrue(any("dependency cycle" in error for error in registry.validate(data)))

    def test_missing_gate_evidence_does_not_pass(self):
        self.assertFalse(gates.passed({name: True for name in gates.COMMON_GATES[:-1]}))


if __name__ == "__main__":
    unittest.main()
