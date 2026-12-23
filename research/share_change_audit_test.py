import unittest
import pandas as pd
from .share_change_audit import compare


class ShareChangeAuditTest(unittest.TestCase):
    def test_exact_near_and_unmatched_evidence_are_separate(self):
        large = pd.DataFrame({'symbol': ['000001.SZ', '000002.SZ', '000003.SZ'],
                              'day': ['20220110', '20220110', '20220110']})
        share = pd.DataFrame({
            'symbol': ['000001', '000002'], 'exchange': ['SZ', 'SZ'],
            'date': ['2022-01-10', '2022-01-14'], 'reason': ['送股上市', '配售A股上市'],
        })
        report, detail = compare(large, share)
        self.assertEqual(report['exact_matches'], 1)
        self.assertEqual(report['near_matches'], 2)
        self.assertEqual(report['unmatched'], 1)
        self.assertTrue(detail.loc[detail.symbol.eq('000002.SZ'), 'near_match'].item())
        self.assertFalse(detail.loc[detail.symbol.eq('000003.SZ'), 'near_match'].item())


if __name__ == '__main__':
    unittest.main()
