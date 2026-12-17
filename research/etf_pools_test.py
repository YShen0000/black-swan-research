import unittest
from unittest.mock import patch

import pandas as pd

from .etf_pools import AUDIT, CAPITALS, POOLS, audit


class EtfPoolsTest(unittest.TestCase):
    def test_registered_pools_pass_cn33_audit(self):
        details, summary = audit()
        self.assertEqual(set(details.capital), set(CAPITALS))
        self.assertTrue(details.reachable.all())
        self.assertEqual(summary["version"], "CN37-v1")

    def test_larger_accounts_do_not_expand_pool_after_observation(self):
        self.assertEqual(POOLS[100_000], POOLS[1_000_000])

    def test_missing_evidence_never_passes(self):
        for column in ('calendar_coverage', 'turnover_p10_60', 'buy_one_lot_cost'):
            frame = pd.read_csv(AUDIT)
            frame.loc[frame.symbol.eq('510300.SH'), column] = float('nan')
            with patch.object(pd, 'read_csv', return_value=frame), self.assertRaisesRegex(ValueError, 'CN37'):
                audit()


if __name__ == "__main__":
    unittest.main()
