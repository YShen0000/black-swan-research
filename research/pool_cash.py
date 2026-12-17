"""CN50: identify the policy and execution sources of closing cash, not returns."""
import numpy as np
import pandas as pd

from . import cash, etf_pools, exit_events, lab, pool_backtest as pool, pool_clock
from .component_ablation import CRISES


POLICY = ('empty', 'volatility', 'overlay')
LOTS = ('below_lot', 'rounding')
OTHER = tuple(key for key in cash.BUCKETS if key not in (*LOTS, 'policy')) + ('denominator',)


def split_target(base, weights, missing):
    if missing:
        if base or weights:
            raise ValueError('Target present on reset')
        return (0., 0., 0.)
    if (len(base) > 2 or not all(0 < value <= .5 for value in base.values()) or
            any(not 0 <= weight <= base.get(symbol, -1) for symbol, weight in weights.items())):
        raise ValueError('Unexpected seat or overlay')
    nominal = len(base)*.5
    return 1-nominal, nominal-sum(base.values()), sum(base.values())-sum(weights.values())


def shares(bridge, base, plan, missing):
    targets = {signal: split_target(base[signal], weights, signal in missing) for signal, weights in plan.items()}
    targets[''] = (0., 0., 0.)
    parts = pd.DataFrame([targets[signal] for signal in bridge.signal], columns=POLICY, index=bridge.index)
    ratios = bridge[list(cash.BUCKETS)].div(bridge.anchor_nav, axis=0)
    if not np.allclose(parts.sum(axis=1), ratios.pop('policy'), atol=1e-10, rtol=0):
        raise ValueError('Policy split does not reconcile')
    ratios['denominator'] = bridge.denominator_ratio
    result = pd.concat([parts, ratios], axis=1)
    actual = bridge.cash/bridge.wealth
    if (not np.isfinite(result).all().all() or
            not np.allclose(result.sum(axis=1), actual, atol=1e-10, rtol=0)):
        raise ValueError('Cash share mismatch')
    result['actual'] = actual
    return result


def periods(days):
    yield 'full', days.notna()
    yield 'early', days.lt('20220101')
    yield 'late', days.ge('20220101')
    yield 'ex2020', ~days.str.startswith('2020')
    for name, (start, end) in CRISES.items():
        if not {start, end}.issubset(set(days)):
            raise ValueError('Missing stress boundary')
        yield name, days.gt(start) & days.le(end)


def gap(small, larger):
    if small['days'] != larger['days']:
        raise ValueError('Calendar mismatch')
    parts = {name: sum(small[key]-larger[key] for key in fields)
             for name, fields in [('policy', POLICY), ('lots', LOTS), ('other', OTHER)]}
    difference = small['actual'] - larger['actual']
    if not np.isclose(sum(parts.values()), difference, atol=1e-10, rtol=0):
        raise ValueError('Cash account gap mismatch')
    leader = next((name for name in ('policy', 'lots') if all(
        abs(parts[name]) > abs(value) + 1e-10 for key, value in parts.items() if key != name)), 'mixed')
    return dict(difference=difference, leader=leader, **parts)


def audit():
    results, rows = [], []
    for capital, plans, _, signals, _, replay, reference, bars in exit_events.inputs():
        missing = set(signals.index[signals.reset])
        for scenario, (_, delay) in pool.SCENARIOS.items():
            for key, plan in plans.items():
                account = replay(capital, scenario, plan)
                prior = reference[capital, scenario, key]
                if (account.cagr, account.dd) != (prior['cagr'], prior['dd']):
                    raise ValueError('CN46 performance differs')
                summary, bridge = cash.cash_bridge(plan, missing, delay, account.daily, account.orders,
                                                   account.holdings, bars)
                daily = shares(bridge, plans['P0'], plan, missing)
                if not np.isclose(daily.actual.mean(), prior['cash_exposure'], atol=1e-10, rtol=0):
                    raise ValueError('CN46 cash differs')
                info = dict(capital=capital, scenario=scenario, key=key)
                sections = {}
                for name, mask in periods(bridge.day):
                    sections[name] = dict(days=int(mask.sum()), **daily.loc[mask].mean().to_dict())
                results.append(dict(**info, sections=sections, max_error=summary['max_error']))
                rows.append(pd.concat([bridge[['day','signal','anchor_nav','wealth','cash','error']], daily],
                                      axis=1).assign(**info))
    index = {(row['capital'], row['scenario'], row['key']): row['sections'] for row in results}
    small, *larger = etf_pools.CAPITALS
    comparisons, decisions = [], {}
    for key in ('P0', 'S75', 'P3'):
        leaders = set()
        for scenario in pool.SCENARIOS:
            for capital in larger:
                for name, short in index[small, scenario, key].items():
                    delta = gap(short, index[capital, scenario, key][name])
                    if name in ('full', 'early', 'late'):
                        leaders.add(delta['leader'])
                    comparisons.append(dict(key=key, scenario=scenario, capital=capital, section=name, **delta))
        decisions[key] = next(iter(leaders)) if len(leaders) == 1 else 'mixed'
    sources = {**lab.SNAPSHOT, **exit_events.CN46, 'CN14.lock.json': lab.forward.fingerprint()}
    return dict(sources=sources, results=results, comparisons=comparisons, decisions=decisions), pd.concat(rows, ignore_index=True)


if __name__ == '__main__':
    print(pool_clock.archive('pool_cash', audit)['decisions'])
