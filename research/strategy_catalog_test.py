import json
import unittest

from . import strategy_catalog


class StrategyCatalogTest(unittest.TestCase):
    def test_catalog_matches_branch_registry(self):
        branches = json.loads((strategy_catalog.HERE / "branches.json").read_text())
        self.assertEqual(strategy_catalog.validate(strategy_catalog.load(), branches), [])

    def test_capital_profiles_are_fixed(self):
        catalog = strategy_catalog.load()
        self.assertEqual(set(catalog["capital_profiles"]), strategy_catalog.CAPITALS)

    def test_first_gate_must_belong_to_branch(self):
        branches = json.loads((strategy_catalog.HERE / 'branches.json').read_text())
        data = strategy_catalog.load()
        data['branches'][0]['first_gate'] = 'CN64'
        self.assertTrue(any('first_gate' in error for error in strategy_catalog.validate(data, branches)))


if __name__ == "__main__":
    unittest.main()
