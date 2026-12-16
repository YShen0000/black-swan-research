"""CN45: compare fixed and decision-date eligibility without changing CN38."""
import json

import numpy as np
import pandas as pd

from . import etf_pools, lab, pool_backtest as pool
from .freeze import ETFS, ROOT, digest
from .model import fee
from .run import metrics


def eligible(history, capital, *, account_for_halt=False):
    day = history.index[-1]
    valid = (np.isfinite(history.close) & history.close.gt(0) &
             np.isfinite(history.adj_factor) & history.adj_factor.gt(0))
    recent = history.turnover.tail(60)
    rows = []
    for symbol in ETFS:
        reasons = []
        coverage = valid[symbol].mean()
        if (account_for_halt and symbol == pool.HALTED_ETF and day >= pool.RESUME_DAY
                and pool.HALT_DAY in history.index):
            if pd.notna(history.close.at[pool.HALT_DAY, symbol]):
                raise ValueError('Unexpected quote during announced ETF halt')
            coverage = valid[symbol].drop(pool.HALT_DAY).mean()
        if coverage < etf_pools.MIN_COVERAGE:
            reasons.append('coverage')
        if len(history) < 200 or not valid[symbol].tail(200).all():
            reasons.append('window')
        values = recent[symbol]
        liquid = len(values) == 60 and np.isfinite(values).all() and values.ge(0).all()
        turnover = values.quantile(.1) if liquid else np.nan
        if not liquid or turnover < etf_pools.MIN_P10_TURNOVER:
            reasons.append('turnover')
        amount = history.close[symbol].iloc[-1] * 100
        cost = amount + fee(day, symbol, amount, False, 1) if valid[symbol].iloc[-1] else np.nan
        if not np.isfinite(cost) or cost > capital * etf_pools.SLOT_FRACTION:
            reasons.append('lot')
        rows.append(dict(day=day, capital=capital, symbol=symbol, fixed=symbol in etf_pools.POOLS[capital],
                         asof=not reasons, reasons=';'.join(reasons), coverage=coverage, turnover_p10=turnover,
                         lot_cost=cost))
    return rows


def decision(frame, day, capital, *, account_for_halt=False):
    history = frame.loc[:day]
    if history.index[-1] != day:
        raise ValueError('Missing signal date')
    rows = eligible(history, capital, account_for_halt=account_for_halt)
    symbols = tuple(row['symbol'] for row in rows if row['asof'])
    market = '510300.SH'
    factors = history.adj_factor[market]
    benchmark = history.close[market] * factors.cumprod()
    monthly = benchmark.loc[~benchmark.index.str[:6].duplicated(keep='last')].tail(10)
    if (len(monthly) < 10 or not (np.isfinite(monthly) & monthly.gt(0)).all()
            or not (np.isfinite(factors) & factors.gt(0)).all()):
        return rows, None, {}
    above = bool(monthly.iloc[-1] > monthly.mean())
    state = {'c1': above, 'below_market': not above}
    window = history.tail(200)
    adjusted = window.close * window.adj_factor.cumprod()
    weights = pool.pool_rotation(adjusted, day, symbols) if symbols else {}
    return rows, state, weights


def differences(details):
    changed = details['fixed'].ne(details['asof']).groupby([details.capital, details.day]).any()
    return {str(capital): int(group.sum()) for capital, group in changed.groupby(level=0)}


def outside_bear(returns):
    start, end = pool.CRISES['2021_2022_bear']
    kept = returns[(returns.index <= start) | (returns.index > end)]
    return metrics(kept, len(kept)/242)[0]


def audit():
    calendar, panel, bars, flags, limits = lab.load()
    frame = panel[['close', 'adj_factor', 'turnover']].unstack().reindex(calendar)
    rows, results = [], []
    for capital, symbols in etf_pools.POOLS.items():
        fixed, rejected = pool.pool_plans(calendar, panel, symbols)
        if rejected or len(fixed) != 108:
            raise ValueError('CN38 signal calendar changed')
        states = pool.states(panel, calendar, list(fixed), symbols)
        dynamic, dynamic_states, missing = {}, {}, set()
        for day in fixed:
            details, state, weights = decision(frame, day, capital)
            short, short_state, short_weights = decision(frame.loc[:day].copy(), day, capital)
            pd.testing.assert_frame_equal(pd.DataFrame(details), pd.DataFrame(short))
            window = frame.loc[:day].tail(200)
            base = pool.pool_rotation(window.close * window.adj_factor.cumprod(), day, symbols)
            if state != short_state or weights != short_weights or base != fixed[day]:
                raise ValueError(f'Prefix mismatch: {capital} {day}')
            if state is not None and state != states[day]:
                raise ValueError(f'Benchmark mismatch: {capital} {day}')
            if not any(row['asof'] for row in details) or state is None:
                missing.add(day)
            dynamic[day] = weights
            dynamic_states[day] = state
            for row in details:
                row.update(fixed_p0=base.get(row['symbol'], 0.), asof_p0=weights.get(row['symbol'], 0.),
                           above=state['c1'] if state else None, reset=day in missing)
            rows.extend(details)
        days = calendar[calendar.index(min(fixed)):]
        for clock, plan, skipped in [('fixed', fixed, rejected), ('asof', dynamic, missing)]:
            for key in pool.KEYS:
                targets = pool.overlay(plan, states if clock == 'fixed' else dynamic_states, key, skipped, ETFS)
                for scenario in pool.SCENARIOS:
                    summary, returns = pool.replay(capital, targets, days, bars, flags, limits, scenario)
                    results.append(dict(capital=capital, clock=clock, key=key, scenario=scenario,
                                        ex_bear_cagr=outside_bear(returns), rejected=len(skipped), **summary))
    details = pd.DataFrame(rows)
    changed = differences(details)
    report = dict(sources={**lab.SNAPSHOT, 'CN14.lock.json': lab.forward.fingerprint()},
                  months=details.day.nunique(), changed=changed, results=results)
    return report, details


def archive(name, run):
    detail = ROOT/f'{name}.csv'
    summary = ROOT/f'{name}.json'
    if detail.exists() or summary.exists():
        raise FileExistsError(f'{name} already exists; use the studio read-only replay')
    report, rows = run()
    json.dumps(report, allow_nan=False)
    rows.to_csv(detail, index=False, mode='x')
    report['csv_sha256'] = digest(detail)
    with summary.open('x') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, allow_nan=False)
    return report


if __name__ == '__main__':
    report = archive('pool_clock', audit)
    print(f"Months with different pools: {report['changed']} out of {report['months']} per account")
