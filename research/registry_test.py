import unittest

from . import gates, registry


class RegistryTest(unittest.TestCase):
    def test_repository_registry_is_valid(self):
        registry.check()

    def test_invalid_registration_fails_closed(self):
        for field, value in [('depends_on', None), ('depends_on', [{}]), ('development_end', '2026-02-30'),
                             ('route_refs', []), ('capital_profiles', ['10000']), ('stop_condition', ' '),
                             ('cost_scenarios', ['']), ('acceptance_gate', {'data': True}),
                             ('acceptance_gate', dict.fromkeys(gates.COMMON_GATES, 1))]:
            with self.subTest(field=field, value=value):
                data = registry.load()
                data['experiments'][0][field] = value
                self.assertTrue(any(field in error for error in registry.validate(data)))

    def test_live_requires_all_gates_and_pinned_source(self):
        data = registry.load()
        record = data['experiments'][-1]
        record.update(status='live_eligible', source_commit='1234567')
        self.assertTrue(any('live status' in error for error in registry.validate(data)))
        record.update(status='live', source_commit='working-tree', acceptance_gate=dict.fromkeys(gates.COMMON_GATES, True))
        self.assertTrue(any('live status' in error for error in registry.validate(data)))

    def test_wrong_route_owner_rejected(self):
        data = registry.load()
        record = data['experiments'][0]
        branches = [{'id': record['branch'], 'evidence': []}, {'id': 'other', 'evidence': record['route_refs']}]
        self.assertTrue(any('wrong branch' in error for error in registry.validate(data, branches=branches)))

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

    def test_provenance_gate_requires_pinned_code_and_causal_artifact(self):
        data = {"experiments": [{
            "id": "X", "status": "candidate", "source_commit": "working-tree",
            "acceptance_gate": {"temporal": True},
        }]}
        self.assertFalse(registry.provenance_audit(data)["promotion_allowed"])

        record = data["experiments"][0]
        record["source_commit"] = "1234567"
        record["causal_evidence"] = {
            "status": "verified", "test": "research.example_test",
            "artifact_sha256": "a" * 64,
        }
        self.assertTrue(registry.provenance_audit(data)["promotion_allowed"])


if __name__ == "__main__":
    unittest.main()
