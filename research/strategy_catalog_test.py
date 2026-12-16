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


if __name__ == "__main__":
    unittest.main()
