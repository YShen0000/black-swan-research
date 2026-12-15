import unittest

from .etf_pools import CAPITALS, POOLS, audit


class EtfPoolsTest(unittest.TestCase):
    def test_registered_pools_pass_cn33_audit(self):
        details, summary = audit()
        self.assertEqual(set(details.capital), set(CAPITALS))
        self.assertTrue(details.reachable.all())
        self.assertEqual(summary["version"], "CN37-v1")

    def test_larger_accounts_do_not_expand_pool_after_observation(self):
        self.assertEqual(POOLS[100_000], POOLS[1_000_000])


if __name__ == "__main__":
    unittest.main()
