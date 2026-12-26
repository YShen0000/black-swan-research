import unittest

from . import factor_evaluation_contract


class FactorEvaluationContractTest(unittest.TestCase):
    def test_frozen_contract_is_ready(self):
        report = factor_evaluation_contract.audit()
        self.assertTrue(report["ready"])
        self.assertEqual(report["capital_profiles"], [10000, 100000, 1000000])
        self.assertEqual(set(report["windows"]), set(factor_evaluation_contract.REQUIRED_WINDOWS))

    def test_contract_rejects_missing_holdout_rule(self):
        contract = factor_evaluation_contract.load()
        contract["rules"] = [rule for rule in contract["rules"] if rule != "report_full_early_late_ex_covid_holdout_and_each_crisis"]
        report = factor_evaluation_contract.validate(contract)
        self.assertFalse(report["ready"])
        self.assertIn("missing rule: report_full_early_late_ex_covid_holdout_and_each_crisis", report["errors"])

    def test_contract_rejects_missing_holdout_window(self):
        contract = factor_evaluation_contract.load()
        del contract["windows"]["holdout"]
        report = factor_evaluation_contract.validate(contract)
        self.assertFalse(report["ready"])
        self.assertIn("missing windows: ['holdout']", report["errors"])

    def test_contract_rejects_wrong_capital_tiers(self):
        contract = factor_evaluation_contract.load()
        contract["capital_profiles"] = [10000, 20000, 1000000]
        report = factor_evaluation_contract.validate(contract)
        self.assertFalse(report["ready"])
        self.assertIn("capital_profiles must be the fixed three capital tiers", report["errors"])

    def test_contract_rejects_empty_crisis_windows(self):
        contract = factor_evaluation_contract.load()
        contract["crisis_windows"] = {}
        report = factor_evaluation_contract.validate(contract)
        self.assertFalse(report["ready"])
        self.assertIn("crisis_windows must not be empty", report["errors"])
