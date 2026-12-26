import unittest

import pandas as pd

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

    def test_decision_cutoff_accepts_past_features_and_next_day_execution(self):
        rows = pd.DataFrame({
            'day': ['2020-01-02', '2020-01-03'],
            'close': [1.0, 1.1],
            'forward_return': [0.1, 0.2],
        })
        result = factor_gate.decision_cutoff_contract(
            rows,
            '2020-01-03',
            feature_columns=['close'],
            label_columns=['forward_return'],
            execution_day='2020-01-06',
        )
        self.assertTrue(result['ok'])
        self.assertTrue(result['future_labels_allowed'])

    def test_decision_cutoff_rejects_future_features_and_same_day_execution(self):
        rows = pd.DataFrame({
            'day': ['2020-01-02', '2020-01-04'],
            'close': [1.0, 1.1],
        })
        result = factor_gate.decision_cutoff_contract(
            rows,
            '2020-01-03',
            feature_columns=['close'],
            execution_day='2020-01-03',
        )
        self.assertFalse(result['ok'])
        self.assertEqual(result['future_feature_rows'], 1)
        self.assertFalse(result['execution_day_after_signal'])

    def test_decision_cutoff_rejects_label_reused_as_feature(self):
        rows = pd.DataFrame({'day': ['2020-01-02'], 'target': [0.1]})
        result = factor_gate.decision_cutoff_contract(
            rows,
            '2020-01-02',
            feature_columns=['target'],
            label_columns=['target'],
        )
        self.assertFalse(result['ok'])
        self.assertEqual(result['feature_label_overlap'], ['target'])

    def test_metadata_contract_requires_explicit_timing_policy(self):
        result = factor_gate.metadata_contract({'id': 'X', 'signal_timing': 'signal close'})
        self.assertFalse(result['timing_contract_ready'])
        self.assertEqual(result['timing_metadata_missing'], ['execution_timing', 'label_policy'])

    def test_metadata_contract_accepts_complete_timing_policy(self):
        result = factor_gate.metadata_contract({
            'signal_timing': 'signal_day_close',
            'execution_timing': 'next_trading_day',
            'label_policy': 'evaluation_only',
        })
        self.assertTrue(result['timing_contract_ready'])

    def test_metadata_contract_accepts_explicit_overlay(self):
        result = factor_gate.metadata_contract(
            {'id': 'X'},
            {
                'signal_timing': 'signal_day_close',
                'execution_timing': 'next_trading_day',
                'label_policy': 'evaluation_only',
            },
        )
        self.assertTrue(result['timing_contract_ready'])
