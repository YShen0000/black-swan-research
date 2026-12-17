import unittest

from . import factor_gate


class FactorGateTest(unittest.TestCase):
    def test_classification_is_strict(self):
        base = {'id': 'X', 'name_zh': 'x', 'group': 'x', 'input_kind': 'stock', 'deps': ['close'], 'warmup': 20, 'status': '已实现'}
        self.assertEqual(factor_gate.classify(base)['classification'], 'price_trading_input_ready')
        base['deps'] = ['book_value']
        self.assertEqual(factor_gate.classify(base)['classification'], 'missing_input')
        base['deps'] = ['close']
        base['status'] = '未复现'
        self.assertEqual(factor_gate.classify(base)['classification'], 'implementation_unverified')

    def test_point_in_time_requires_strict_order(self):
        class Index:
            pass
        import pandas as pd
        panel = pd.DataFrame(index=pd.MultiIndex.from_tuples([('20200102', 'A'), ('20210104', 'A')], names=['day','symbol']))
        manifest = {'pools': {'2020': {'asof': '20191231', 'stocks': ['A']}, '2021': {'asof': '20210104', 'stocks': ['A']}}}
        with self.assertRaises(ValueError):
            factor_gate.point_in_time(manifest, panel)
