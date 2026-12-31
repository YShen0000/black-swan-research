import unittest

from .health import audit


class HealthTest(unittest.TestCase):
    def test_health_is_read_only_and_reports_both_routes(self):
        report = audit()
        self.assertEqual(report["version"], "research-health-v1")
        self.assertTrue(report["read_only"])
        self.assertFalse(report["signal_generated"])
        self.assertFalse(report["future_returns_recorded"])
        self.assertFalse(report["broker_order_submitted"])
        self.assertIn("route_a_forward", report["checks"])
        self.assertIn("route_a_etf_coverage", report["checks"])
        self.assertTrue(report["checks"]["route_a_etf_coverage"]["read_only"])
        self.assertIn("coverage_status", report["checks"]["route_a_etf_coverage"])
        self.assertIn("catalog_status", report["checks"]["route_a_etf_coverage"])
        self.assertFalse(report["checks"]["route_a_etf_coverage"]["historical_research_admission"])
        self.assertIn("route_b_gate", report["checks"])
        freshness = report["checks"]["catalog"]["freshness"]
        self.assertEqual(freshness["mode"], "frozen")
        self.assertIn("snapshot_end", freshness)
        self.assertIn("as_of", freshness)
        self.assertIn("lag_days", freshness)
        self.assertIn("route_b_scoped_audit", report["checks"])
        self.assertIn("route_b_ftshare_contract", report["checks"])
        self.assertFalse(report["checks"]["route_b_ftshare_contract"]["contract_passed"])
        self.assertFalse(report["checks"]["route_b_ftshare_contract"]["admission"])
        self.assertIn("route_b_holder_contract", report["checks"])
        self.assertFalse(report["checks"]["route_b_holder_contract"]["holder_entitlement_proven"])
        self.assertFalse(report["checks"]["route_b_holder_contract"]["admission"])
        self.assertIn("route_b_ftshare_coverage", report["checks"])
        self.assertEqual(report["checks"]["route_b_ftshare_coverage"]["version"], "route-b-ftshare-coverage-v2")
        self.assertFalse(report["checks"]["route_b_ftshare_coverage"]["mapping_allowed"])
        self.assertFalse(report["checks"]["route_b_ftshare_coverage"]["route_b_admission"])
        self.assertIn("factor_input_audit", report["checks"])
        self.assertIn("quark_semantic_status", report["checks"]["free_sources"])
        contract = report["checks"]["factor_input_audit"]["evaluation_contract"]
        self.assertTrue(contract["ready"])
        self.assertEqual(contract["capital_profiles"], [10000, 100000, 1000000])
        self.assertEqual(contract["windows"], ["early", "ex_covid", "full", "holdout", "late"])

    def test_route_b_gate_is_explicit_not_hidden_by_overall_health(self):
        report = audit()
        self.assertIn(report["checks"]["route_b_gate"]["allowed"], (True, False))
        self.assertIn("decision", report["checks"]["route_b_gate"])


if __name__ == "__main__":
    unittest.main()
