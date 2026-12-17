"""CN48: cross the ETF eligibility budget with the actual trading account."""
import json
from math import isclose, isfinite

import pandas as pd

from . import etf_pools, exit_events, lab, pool_backtest, pool_clock
from .freeze import ROOT, digest


CN47 = {'exit_events.csv': '865cd372df4bda25fd5066ab9dd4e21d573672d9ea7854da7d2c4e0c22f30333',
        'exit_events.json': '755fa6a208ab9f726dd8482ecc8e673d92ac8e237b43df6a8b2a3c3d54bdf33f'}
SMALL = 10_000


def decompose(matrix, larger):
    small, large = matrix[SMALL, SMALL], matrix[larger, larger]
    pool_small = matrix[larger, SMALL] - small
    pool_large = large - matrix[SMALL, larger]
    selection = (pool_small + pool_large) / 2
    execution = ((matrix[SMALL, larger] - small) + (large - matrix[larger, SMALL])) / 2
    if not isclose(selection + execution, large - small, abs_tol=1e-8):
        raise ValueError('Unbalanced attribution')
    flips = all(matrix[SMALL, capital] * matrix[larger, capital] < 0 for capital in (SMALL, larger))
    return dict(larger=larger, pool_small=pool_small, pool_large=pool_large, selection=selection,
                execution=execution, difference=large-small, explains=flips and abs(selection) > abs(execution))


def verify_eligibility(small, large, capital):
    columns = ['day', 'symbol', 'coverage', 'turnover_p10', 'lot_cost', 'above', 'reset']
    pd.testing.assert_frame_equal(small[columns], large[columns], check_exact=True)
    changes = []
    for left, right in zip(small.itertuples(), large.itertuples(), strict=True):
        if left.eligible == right.eligible:
            continue
        if (left.reasons != 'lot' or not right.eligible or right.reasons or
                not SMALL * etf_pools.SLOT_FRACTION < left.lot_cost <= capital * etf_pools.SLOT_FRACTION):
            raise ValueError('Eligibility difference not explained by one lot')
        changes.append(dict(day=left.day, symbol=left.symbol, cost=left.lot_cost))
    return changes


def measure(actual, alternative, event, monthly, plans):
    nav = float(actual.daily.at[event['start'], 'wealth'])
    if not isfinite(nav) or nav <= 0:
        raise ValueError('Invalid initial wealth')
    scale = 10_000 / nav
    stock = (event['avoided'] - event['missed']) * scale
    defensive, costs, net = (event[key] * scale for key in ('defensive', 'fees', 'net'))
    if not isclose(stock + defensive - costs, net, abs_tol=1e-7):
        raise ValueError('Event components do not reconcile')
    for row in monthly:
        day, until = row['day'], row['until']
        for name, account, key in [('actual', actual, 'P3'), ('alternative', alternative, 'P0')]:
            orders = account.orders
            period = orders[orders.day.gt(day) & orders.day.le(until)]
            row[name + '_targets'] = json.dumps(plans[key][day], sort_keys=True)
            row[name + '_below_lot'] = ';'.join(period.loc[period.status.eq('below_lot'), 'symbol'])
            row[name + '_bought'] = ';'.join(period.loc[period.qty.gt(0), 'symbol'])
        row['net_bp'] = row['net'] * scale
    return dict(start=event['start'], release=event['release'], nav=nav, stock=stock, defensive=defensive,
                costs=costs, net=net, fee_flip=(stock + defensive)*net < 0)


def audit():
    for filename, expected in CN47.items():
        if digest(ROOT/filename) != expected:
            raise ValueError(f'CN47 input changed: {filename}')
    previous = json.loads((ROOT/'exit_events.json').read_bytes())
    sources = {**lab.SNAPSHOT, **exit_events.CN46, 'CN14.lock.json': lab.forward.fingerprint()}
    if previous['sources'] != sources:
        raise ValueError('CN47 source mismatch')
    original = {(row['capital'], row['scenario'], event['start']): event
                for row in previous['results'] for event in row['events'] if event['release'] and event['affected']}
    results, details, changes = [], [], {}
    matrices = {}
    for budget, plans, saved, signals, groups, replay, _, _ in exit_events.inputs():
        if budget == SMALL:
            small = saved
        else:
            differences = verify_eligibility(small, saved, budget)
            changes[str(budget)] = dict(eligibility=differences, **{
                key: sorted(saved.loc[saved[key].ne(small[key]), 'day'].unique().tolist())
                for key in ('P0', 'removed')})
        for capital in etf_pools.CAPITALS:
            for scenario in pool_backtest.SCENARIOS:
                actual = replay(capital, scenario, plans['P3'])
                for months, release in groups:
                    if not release or not signals.loc[months, 'removed'].gt(0).any():
                        continue
                    restored = {**plans['P3'], **{day: plans['P0'][day] for day in months}}
                    alternative = replay(capital, scenario, restored)
                    event, monthly = exit_events.attribute(actual, alternative, months, release, signals.removed)
                    if budget == capital and event != original.pop((capital, scenario, months[0])):
                        raise ValueError('Original event changed')
                    summary = measure(actual, alternative, event, monthly, plans)
                    matrices.setdefault((scenario, months[0]), {})[budget, capital] = summary['net']
                    results.append(dict(budget=budget, capital=capital, scenario=scenario, **summary))
                    details.extend(dict(budget=budget, capital=capital, scenario=scenario, start=months[0], **row)
                                   for row in monthly)
    if original or len(matrices) != 9 or any(len(matrix) != 9 for matrix in matrices.values()):
        raise ValueError('Incomplete cross of account sizes and events')
    attribution = [dict(start=start, scenario=scenario, **decompose(matrix, larger))
                   for (scenario, start), matrix in matrices.items() for larger in etf_pools.CAPITALS if larger != SMALL]
    report = dict(sources={**sources, **CN47}, eligibility=changes, results=results, attribution=attribution)
    return report, pd.DataFrame(details)


if __name__ == '__main__':
    report = pool_clock.archive('exit_capital', audit)
    for row in report['attribution']:
        print(row)
