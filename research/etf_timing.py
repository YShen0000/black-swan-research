"""CN46: separate the P3 timing rule from a static reduction in equity risk."""
import numpy as np
import pandas as pd

from . import etf_pools, lab, pool_backtest as pool, pool_clock
from .freeze import ETFS


def check_panel(calendar, panel):
    grid = pd.MultiIndex.from_product([calendar, ETFS], names=panel.index.names)
    if grid.difference(panel.index).tolist() != [(pool.HALT_DAY, pool.HALTED_ETF)] or len(panel) != len(grid)-1:
        raise ValueError('Expected exactly the documented 159915 halt, no additional gaps')
    prices = panel[['close', 'adj_factor']]
    if panel.suspended.any() or not (np.isfinite(prices) & prices.gt(0)).all().all():
        raise ValueError('Unexpected suspended quote or invalid price inputs')


def haircut(weights):
    return {symbol: weight * .75 if symbol in pool.STOCK_ETFS else weight
            for symbol, weight in weights.items()}


def targets(frame, dates, capital, clock):
    base, states, skipped, detail = {}, {}, set(), []
    for day in dates:
        rows, state, weights = pool_clock.decision(frame, day, capital, account_for_halt=clock == 'halt')
        prefix = frame.loc[:day].copy()
        short, signal, allocation = pool_clock.decision(prefix, day, capital, account_for_halt=clock == 'halt')
        pd.testing.assert_frame_equal(pd.DataFrame(rows), pd.DataFrame(short))
        if signal != state or allocation != weights:
            raise ValueError(f'Future dependency: {day}, {capital}, {clock}')
        if state is None or not any(row['asof'] for row in rows):
            skipped.add(day)
        base[day], states[day] = weights, state
        detail.extend(rows)
    plans = {'P0': base, 'S75': {day: haircut(weights) for day, weights in base.items()},
             'P3': pool.overlay(base, states, 'P3', skipped, ETFS)}
    for row in detail:
        day, symbol = row['day'], row['symbol']
        row.update(clock=clock, eligible=row.pop('asof'), reset=day in skipped,
                   above=states[day]['c1'] if states[day] else None)
        del row['fixed']
        for key, plan in plans.items():
            row[key] = plan[day].get(symbol, 0.)
        row['removed'] = row['P0'] - row['P3']
    return plans, detail


def compare(results, control):
    table = pd.DataFrame(results).set_index(['clock', 'capital', 'scenario', 'key'])
    delta = table.xs('P3', level='key') - table.xs(control, level='key')
    comparisons = []
    for (clock, capital), group in delta.groupby(level=['clock', 'capital']):
        group = group.droplevel(['clock', 'capital'])
        if set(group.index) != set(pool.SCENARIOS) or not group.index.is_unique or group.isna().any().any():
            raise ValueError('Incomplete paired paths')
        failed = []
        for scenario, pair in group.iterrows():
            if control == 'S75' and abs(pair.stock_exposure) > .02 + 1e-12:
                failed.append(scenario + ':exposure')
            if pair.cagr <= 0:
                failed.append(scenario + ':cagr')
            if pair.dd > 0:
                failed.append(scenario + ':dd')
        for field in ('early_cagr', 'late_cagr', 'ex2020_cagr', 'ex_bear_cagr'):
            if group.at['base', field] <= 0:
                failed.append(field)
        comparisons.append(dict(clock=clock, capital=int(capital), control=control, failed=failed,
                                max_exposure_gap=float(group.stock_exposure.abs().max())))
    return comparisons


def schedule(calendar):
    dates = [day for day, following in zip(calendar, calendar[1:])
             if following >= '20180101' and following[:6] != day[:6]]
    if len(dates) != 108 or dates[0] != '20171229' or dates[-1] != '20261130':
        raise ValueError('Changed monthly calendar')
    return dates


def audit():
    calendar, panel, bars, flags, limits = lab.load()
    check_panel(calendar, panel)
    frame = panel[['close', 'adj_factor', 'turnover']].unstack().reindex(calendar)
    dates = schedule(calendar)
    days = calendar[calendar.index(dates[0]):]
    results, detail = [], []
    for capital in etf_pools.CAPITALS:
        for clock in ('asof', 'halt'):
            plans, rows = targets(frame, dates, capital, clock)
            detail.extend(rows)
            for key, plan in plans.items():
                for scenario in pool.SCENARIOS:
                    summary, returns = pool.replay(capital, plan, days, bars, flags, limits, scenario)
                    results.append(dict(capital=capital, clock=clock, key=key, scenario=scenario,
                                        ex_bear_cagr=pool_clock.outside_bear(returns), **summary))
    rows = pd.DataFrame(detail)
    by_product = rows.pivot(index=['capital', 'day', 'symbol'], columns='clock', values='eligible')
    changed = by_product[by_product['asof'] != by_product.halt].reset_index()
    if (changed.empty or not changed.symbol.eq(pool.HALTED_ETF).all() or not changed.halt.all()
            or not changed.day.ge(pool.RESUME_DAY).all()):
        raise ValueError('Halt correction changed unrelated eligibility')
    comparisons = compare(results, 'S75') + compare(results, 'P0')
    report = dict(sources={**lab.SNAPSHOT, 'CN14.lock.json': lab.forward.fingerprint()},
                  months=len(dates), changed=changed.day.nunique(), first_change=changed.day.min(),
                  results=results, comparisons=comparisons)
    return report, rows


if __name__ == '__main__':
    report = pool_clock.archive('etf_timing', audit)
    print(pd.DataFrame(report['comparisons']).to_string(index=False))
