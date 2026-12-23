"""CN71: explain ETF target weights versus lot-aware execution by capital.

This is a diagnostic replay. It keeps the registered P0/P3 signals unchanged
and records how much of each target is actually held after whole-lot fills.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from . import etf_pools, lab, pool_backtest as pool
from .freeze import ROOT
TARGET_COLUMNS = [
    'signal', 'execution', 'symbol', 'target_weight', 'pretrade_nav',
    'target_value', 'posttrade_wealth', 'actual_value', 'actual_weight',
    'implementation_rate', 'unimplemented_value', 'over_target_value',
    'trade_value', 'trade_fees', 'filled_orders',
]


def _signal_execution_days(plan, days, delay=1):
    """Map each signal to its scheduled execution session.

    The simulator applies a signal from ``delay`` sessions earlier. Keeping
    this mapping explicit prevents a signal date from being mistaken for an
    execution date, especially in the delayed scenario.
    """
    calendar = list(days)
    positions = {str(day): index for index, day in enumerate(calendar)}
    result = {}
    for signal in plan:
        index = positions.get(str(signal))
        if index is not None and index + delay < len(calendar):
            result[signal] = calendar[index + delay]
    return result


def _pretrade_nav(daily, capital):
    """Return the account NAV used before each day's opening rebalance."""
    if daily.empty:
        return pd.Series(dtype=float, index=daily.index)
    nav = pd.to_numeric(daily.wealth, errors='coerce').shift(1)
    nav.iloc[0] = float(capital)
    return nav


def _target_rows(plan, capital, days, execution_days=None, pretrade_nav=None):
    """Build target amounts using the NAV immediately before execution.

    ``execution_days`` is signal -> execution. A target that cannot be bought
    remains a target with zero actual value; it is never reassigned to another
    ETF.
    """
    execution_days = execution_days or {}
    allowed = set(days)
    nav = pretrade_nav if pretrade_nav is not None else pd.Series(dtype=float)
    rows = []
    for signal, weights in plan.items():
        execution = execution_days.get(signal)
        if execution not in allowed:
            continue
        basis = float(nav.get(execution, capital))
        for symbol, target in weights.items():
            rows.append(dict(signal=signal, execution=execution, symbol=symbol,
                             target_weight=float(target), pretrade_nav=basis,
                             target_value=basis * float(target)))
    return pd.DataFrame(rows, columns=TARGET_COLUMNS[:6])


def _execution_detail(orders, holdings, daily, plan, capital, days, execution_days=None):
    """Reconcile targets with post-trade holdings, not with buy tickets.

    A buy ticket is not a position: an existing holding may need no buy, a
    rebalance may contain sells, and a failed lot/limit order leaves cash. The
    actual exposure therefore comes from the position snapshot on the mapped
    execution day.
    """
    if execution_days is None:
        execution_days = {}
        if not orders.empty:
            execution_days.update(orders.groupby('signal').day.min().to_dict())
    targets = _target_rows(plan, capital, daily.index, execution_days,
                           _pretrade_nav(daily, capital))
    if targets.empty:
        targets = pd.DataFrame(columns=TARGET_COLUMNS[:6])

    position_values = {}
    if not holdings.empty:
        position_frame = holdings[['day', 'symbol', 'value']].copy()
        position_frame['value'] = pd.to_numeric(position_frame['value'], errors='coerce').fillna(0.)
        position_values = position_frame.groupby(['day', 'symbol']).value.sum().to_dict()
    wealth = pd.to_numeric(daily.wealth, errors='coerce')
    actual = [float(position_values.get((row.execution, row.symbol), 0.))
              for row in targets.itertuples()]
    targets['posttrade_wealth'] = targets.execution.map(wealth).astype(float)
    targets['actual_value'] = actual
    targets['actual_weight'] = targets.actual_value / targets.posttrade_wealth.replace(0, np.nan)
    targets['implementation_rate'] = targets.actual_value / targets.target_value.replace(0, np.nan)
    targets['unimplemented_value'] = (targets.target_value - targets.actual_value).clip(lower=0.)
    targets['over_target_value'] = (targets.actual_value - targets.target_value).clip(lower=0.)

    if orders.empty:
        trade_summary = pd.DataFrame(columns=['signal', 'symbol', 'trade_value', 'trade_fees', 'filled_orders'])
    else:
        trades = orders.loc[orders.qty.ne(0), ['signal', 'symbol', 'qty', 'price', 'cost']].copy()
        trades['trade_value'] = trades.qty.abs() * trades.price
        trade_summary = trades.groupby(['signal', 'symbol'], as_index=False).agg(
            trade_value=('trade_value', 'sum'), trade_fees=('cost', 'sum'),
            filled_orders=('qty', 'count'))
    targets = targets.merge(trade_summary, how='left', on=['signal', 'symbol'])
    for column in ('trade_value', 'trade_fees', 'filled_orders'):
        targets[column] = targets[column].fillna(0.)

    groups = {**dict.fromkeys(pool.STOCK_ETFS, 'stock'), '518880.SH': 'gold', '511010.SH': 'bond'}
    if holdings.empty:
        exposure = pd.DataFrame(index=daily.index)
    else:
        values = holdings[['day', 'symbol', 'value']].copy()
        values['asset_class'] = values.symbol.map(groups).fillna('other')
        exposure = values.groupby(['day', 'asset_class']).value.sum().unstack(fill_value=0.)
        exposure = exposure.reindex(daily.index, fill_value=0.)
    denominator = wealth.replace(0, np.nan)
    exposure = exposure.div(denominator, axis=0)
    exposure['cash'] = pd.to_numeric(daily.cash, errors='coerce') / denominator
    for key in ('stock', 'bond', 'gold', 'cash'):
        if key not in exposure:
            exposure[key] = 0.
    exposure = exposure[['stock', 'bond', 'gold', 'cash']]

    detail = targets.groupby('signal', as_index=False).agg(
        execution=('execution', 'first'), pretrade_nav=('pretrade_nav', 'first'),
        target_value=('target_value', 'sum'), actual_value=('actual_value', 'sum'),
        unimplemented_value=('unimplemented_value', 'sum'),
        over_target_value=('over_target_value', 'sum'), trade_value=('trade_value', 'sum'),
        trade_fees=('trade_fees', 'sum'), filled_orders=('filled_orders', 'sum'))
    detail['implementation_rate'] = detail.actual_value / detail.target_value.replace(0, np.nan)
    return targets, detail, exposure


def evaluate() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    calendar, panel, bars, flags, limits = lab.load()
    rows, monthly, exposures = [], [], []
    for capital, symbols in etf_pools.POOLS.items():
        base, rejected = pool.pool_plans(calendar, panel, symbols)
        states = pool.states(panel, calendar, sorted(base), symbols)
        plans = {'P0': base, 'P3': pool.overlay(base, states, 'P3', rejected, symbols)}
        days = calendar[calendar.index(min(base)):]
        for policy, plan in plans.items():
            for scenario in pool.SCENARIOS:
                daily, orders, holdings = pool.account(capital, plan, days, bars, flags, limits, scenario)
                delay = pool.SCENARIOS[scenario][1]
                execution_days = _signal_execution_days(plan, days, delay)
                _, monthly_rows, exposure = _execution_detail(
                    orders, holdings, daily, plan, capital, days, execution_days)
                monthly_rows['capital'] = capital
                monthly_rows['policy'] = policy
                monthly_rows['scenario'] = scenario
                monthly.append(monthly_rows)
                summary = dict(capital=capital, policy=policy, scenario=scenario,
                               target_value=float(monthly_rows.target_value.sum()),
                               actual_value=float(monthly_rows.actual_value.sum()),
                               unimplemented_value=float(monthly_rows.unimplemented_value.sum()),
                               implementation_rate=float(monthly_rows.actual_value.sum() /
                                                         monthly_rows.target_value.sum())
                               if monthly_rows.target_value.sum() else 1.,
                               average_cash=float(exposure.cash.iloc[1:].mean()),
                               average_stock=float(exposure.stock.iloc[1:].mean()),
                               average_bond=float(exposure.bond.iloc[1:].mean()),
                               average_gold=float(exposure.gold.iloc[1:].mean()),
                               trades=int(orders.qty.ne(0).sum()), fees=float(orders.cost.sum()))
                rows.append(summary)
                daily_exposure = exposure.reset_index(names='day')
                daily_exposure['capital'] = capital
                daily_exposure['policy'] = policy
                daily_exposure['scenario'] = scenario
                exposures.append(daily_exposure)
    return pd.DataFrame(rows), pd.concat(monthly, ignore_index=True), pd.concat(exposures, ignore_index=True), {
        'decision': 'diagnostic only; P0/P3 signals and execution rules unchanged',
        'snapshot': lab.SNAPSHOT,
    }


def main() -> None:
    summary, monthly, exposure, report = evaluate()
    summary.to_csv(ROOT / 'etf_capital.csv', index=False, float_format='%.10g')
    monthly.to_csv(ROOT / 'etf_capital_monthly.csv', index=False, float_format='%.10g')
    exposure.to_csv(ROOT / 'etf_capital_exposure.csv', index=False, float_format='%.10g')
    (ROOT / 'etf_capital.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(summary.to_string(index=False))


if __name__ == '__main__':
    main()
