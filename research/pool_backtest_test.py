import unittest

from .etf_pools import POOLS
from .pool_backtest import KEYS, pool_rotation


class PoolBacktestTest(unittest.TestCase):
    def test_pool_keys_and_sizes_are_fixed(self):
        self.assertEqual(KEYS, ("P0", "P1", "P3"))
        self.assertEqual(len(POOLS[10_000]), 4)
        self.assertEqual(len(POOLS[100_000]), 5)


if __name__ == "__main__":
    unittest.main()
