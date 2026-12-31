import unittest
from types import SimpleNamespace

from .cn119 import lot_adaptive_weights


class CN119ProtocolTest(unittest.TestCase):
    def test_selects_largest_affordable_equal_weight_subset(self):
        bars = {'20200131': {
            '510300.SH': SimpleNamespace(close=10.0),
            '510500.SH': SimpleNamespace(close=20.0),
            '518880.SH': SimpleNamespace(close=40.0),
        }}
        weights = {symbol: 1 / 3 for symbol in bars['20200131']}
        result = lot_adaptive_weights(4000, weights, bars, '20200131')
        self.assertEqual(result, {'510300.SH': 0.5, '510500.SH': 0.5})

    def test_rejects_non_equal_targets(self):
        bars = {'20200131': {'510300.SH': SimpleNamespace(close=10.0)}}
        with self.assertRaises(ValueError):
            lot_adaptive_weights(3000, {'510300.SH': 0.4, '510500.SH': 0.6}, bars, '20200131')
