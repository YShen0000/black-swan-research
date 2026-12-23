import unittest

import pandas as pd

from .etf_capital import _execution_detail, _signal_execution_days


class ETFCapitalTest(unittest.TestCase):
    @staticmethod
    def _daily():
        return pd.DataFrame(
            dict(wealth=[12000., 11999.], cash=[12000., 5999.]),
            index=pd.Index(['20260130', '20260202'], name='day'),
        )

    def test_signal_execution_mapping_and_pretrade_nav(self):
        plan = {'20260130': {'510300.SH': .5, '511010.SH': .5}}
        mapping = _signal_execution_days(plan, self._daily().index, delay=1)
        self.assertEqual(mapping, {'20260130': '20260202'})

        orders = pd.DataFrame([
            dict(signal='20260130', day='20260202', symbol='510300.SH', qty=100,
                 price=60., cost=1.),
        ])
        holdings = pd.DataFrame([
            dict(day='20260130', symbol='510300.SH', value=0.),
            dict(day='20260202', symbol='510300.SH', value=6000.),
        ])
        targets, monthly, _ = _execution_detail(
            orders, holdings, self._daily(), plan, 10000,
            self._daily().index, mapping,
        )

        stock = targets.loc[targets.symbol.eq('510300.SH')].iloc[0]
        bond = targets.loc[targets.symbol.eq('511010.SH')].iloc[0]
        self.assertEqual(stock.execution, '20260202')
        self.assertAlmostEqual(stock.pretrade_nav, 12000.)
        self.assertAlmostEqual(stock.target_value, 6000.)
        self.assertAlmostEqual(stock.actual_value, 6000.)
        self.assertAlmostEqual(bond.actual_value, 0.)
        self.assertAlmostEqual(bond.unimplemented_value, 6000.)
        self.assertAlmostEqual(float(monthly.actual_value.iloc[0]), 6000.)
        self.assertAlmostEqual(float(monthly.implementation_rate.iloc[0]), .5)

    def test_existing_holding_and_sell_use_posttrade_snapshot(self):
        plan = {'20260130': {'510300.SH': .5, '518880.SH': .5}}
        orders = pd.DataFrame([
            dict(signal='20260130', day='20260202', symbol='510300.SH', qty=-50,
                 price=100., cost=1.),
            dict(signal='20260130', day='20260202', symbol='518880.SH', qty=100,
                 price=50., cost=1.),
        ])
        holdings = pd.DataFrame([
            dict(day='20260202', symbol='510300.SH', value=5000.),
            dict(day='20260202', symbol='518880.SH', value=5000.),
        ])
        daily = pd.DataFrame(
            dict(wealth=[10000., 10000.], cash=[10000., 0.]),
            index=pd.Index(['20260130', '20260202'], name='day'),
        )
        targets, monthly, _ = _execution_detail(
            orders, holdings, daily, plan, 10000, daily.index,
            {'20260130': '20260202'},
        )

        self.assertEqual(dict(zip(targets.symbol, targets.actual_value)),
                         {'510300.SH': 5000., '518880.SH': 5000.})
        self.assertAlmostEqual(float(monthly.actual_value.iloc[0]), 10000.)
        self.assertAlmostEqual(float(monthly.trade_value.iloc[0]), 10000.)
        self.assertAlmostEqual(float(monthly.trade_fees.iloc[0]), 2.)

    def test_unimplemented_target_is_not_redistributed(self):
        orders = pd.DataFrame([
            dict(signal='20260130', day='20260202', symbol='510300.SH', qty=100,
                 price=10., cost=1.),
        ])
        holdings = pd.DataFrame([
            dict(day='20260202', symbol='510300.SH', value=1001.),
        ])
        daily = pd.DataFrame(
            dict(wealth=[10000.], cash=[8999.]),
            index=pd.Index(['20260202'], name='day'),
        )
        plan = {'20260130': {'510300.SH': .5, '511010.SH': .5}}
        targets, monthly, exposure = _execution_detail(
            orders, holdings, daily, plan, 10000, daily.index,
        )
        self.assertAlmostEqual(float(targets.loc[targets.symbol.eq('511010.SH'), 'actual_value'].iloc[0]), 0.)
        self.assertAlmostEqual(float(monthly.unimplemented_value.iloc[0]), 8999.)
        self.assertAlmostEqual(float(monthly.implementation_rate.iloc[0]), .1001)
        self.assertAlmostEqual(float(exposure.cash.iloc[0]), .8999)
