"""CN58: identify original ETF reservations that rely on inferred cash distributions."""
from collections import Counter

import numpy as np
import pandas as pd

from . import exit_events, lab, pool_backtest as pool, pool_clock
from .freeze import ETFS, ROOT


LAGS = (1, 3, 5, 10, 20, None)
TOLERANCE = 1e-7


def action_list(panel, references):
    if not panel.index.is_unique or not references.index.is_unique or not panel.index.is_monotonic_increasing:
        raise ValueError('Invalid ETF event keys')
    previous = panel.close.groupby(level='symbol').shift()
    actions = panel[(panel.adj_factor != 1) | (panel.dividend != 0) | (panel.split != 0)]
    result = []
    for key, row in actions.iterrows():
        day, symbol = key
        prior = float(previous.at[key])
        if (not np.isfinite([prior, row.adj_factor, row.dividend, row.split]).all() or prior <= 0 or
                row.adj_factor <= 0 or min(row.dividend, row.split) < 0 or (row.split and row.dividend)):
            raise ValueError(f'Invalid ETF event: {key}')
        implied = prior * (1 - (1+row.split)/row.adj_factor)
        if abs(implied-row.dividend) > .0005 + TOLERANCE:
            raise ValueError(f'ETF amount mismatch: {key}')
        expected = (prior-row.dividend)/(1+row.split)
        reference = references.get(key)
        if pd.isna(reference):
            status, reference = 'missing', None
        elif abs(reference-prior) <= .001 + TOLERANCE:
            status = 'raw'
        elif abs(reference-expected) <= .001 + TOLERANCE:
            status = 'consistent'
        else:
            status = 'unexplained'
        result.append(dict(day=day, symbol=symbol, prior=prior, factor=float(row.adj_factor),
                           inferred=float(row.dividend), split=float(row.split), expected=expected,
                           reference=reference, status=status, held_paths=0))
    return result


def entitlements(daily, holdings, actions):
    positions = holdings.pivot(index='day', columns='symbol', values='qty').reindex(daily.index).fillna(0.)
    prior = positions.shift(1, fill_value=0.)
    income = pd.Series(0., index=daily.index)
    held = []
    for event in actions:
        day, symbol = event['day'], event['symbol']
        if day not in prior.index or symbol not in prior.columns:
            continue
        qty = int(prior.at[day, symbol])
        if qty:
            amount = event['inferred']*qty
            income.at[day] += amount
            held.append(dict(day=day, symbol=symbol, qty=qty, amount=amount))
    if not np.allclose(income, daily.dividends, atol=TOLERANCE, rtol=0):
        raise ValueError('Previous-close ETF income mismatch')
    return held


def stress(daily, orders, held, capital):
    if (not daily.index.is_monotonic_increasing or not daily.index.is_unique or
            not np.allclose(daily.cash.shift(1, fill_value=capital), daily.opening_cash, atol=TOLERANCE, rtol=0) or
            not orders.day.isin(daily.index).all() or (orders.signal >= orders.day).any()):
        raise ValueError('Invalid pre-open timeline')
    reserve = orders.groupby('day').buy_reserved.sum().reindex(daily.index, fill_value=0.)
    if (not np.isfinite(orders.buy_reserved).all() or (orders.buy_reserved < 0).any() or
            (reserve > daily.opening_cash + TOLERANCE).any() or (daily.buy_cost > reserve + TOLERANCE).any()):
        raise ValueError('Unfunded D+1 reservation')
    dates = {day: index for index, day in enumerate(daily.index)}
    buys = daily.loc[reserve > 0, ['opening_cash', 'buy_cost']].assign(reserved=reserve)
    rows = []
    for day, row in buys.iterrows():
        income = [(dates[day]-dates[item['day']], item) for item in held if item['day'] < day and item['amount'] > 0]
        headroom = row.opening_cash-row.reserved
        cumulative, safe = 0., None
        for age, item in sorted(income, key=lambda pair: pair[0]):
            cumulative += item['amount']
            if cumulative > headroom + TOLERANCE:
                safe = age
                break
        result = dict(day=day, opening=row.opening_cash, reserved=row.reserved, spent=row.buy_cost, safe_lag=safe)
        for lag in LAGS:
            pending = sum(item['amount'] for age, item in income if lag is None or age < lag)
            result['pending_'+str(lag or 'locked')] = pending
        rows.append(result)
    detail = pd.DataFrame(rows)
    if detail.empty:
        raise ValueError('No original buy reservations')
    scenarios = {}
    for lag in LAGS:
        key = str(lag or 'locked')
        pending = detail['pending_'+key]
        free = detail.opening-pending
        gaps = detail.reserved-free
        missing = detail.spent-free
        invalid = gaps > TOLERANCE
        if not invalid.equals(detail.safe_lag.notna() if lag is None else detail.safe_lag.lt(lag)):
            raise ValueError('Lag boundary mismatch')
        first = detail.loc[invalid, 'day'].iloc[0] if invalid.any() else None
        withheld = [item for item in held if first and item['amount'] > 0 and item['day'] < first and
                    (lag is None or dates[first]-dates[item['day']] < lag)]
        scenarios[key] = dict(days=int(invalid.sum()), first=first, withheld=withheld,
                              max_gap=float(gaps[invalid].max()) if first else 0.,
                              spent_days=int((missing > TOLERANCE).sum()),
                              max_spent_gap=float(missing.max()) if missing.max() > TOLERANCE else 0.)
    boundary = int(detail.safe_lag.min()) if detail.safe_lag.notna().any() else None
    return dict(days=len(detail), safe_lag=boundary, held=held, lags=scenarios), detail


def audit():
    _, panel, *_ = lab.load()
    limits = pd.read_parquet(ROOT/'cache'/lab.validation.DEVELOPMENT_END/'limits.parquet',
                             filters=[('symbol','in',list(ETFS))]).set_index(['day','symbol'])
    actions = action_list(panel, limits.pre_close)
    results, records, counts = [], [], Counter()
    for capital, plans, _, _, _, replay, reference, _ in exit_events.inputs():
        for scenario in pool.SCENARIOS:
            for rule, plan in plans.items():
                account = replay(capital, scenario, plan)
                prior = reference[capital, scenario, rule]
                if (account.cagr, account.dd) != (prior['cagr'], prior['dd']):
                    raise ValueError('CN46 account changed')
                held = entitlements(account.daily, account.holdings, actions)
                counts.update((item['day'], item['symbol']) for item in held)
                summary, detail = stress(account.daily, account.orders, held, capital)
                results.append(dict(capital=capital, scenario=scenario, rule=rule, **summary))
                records.append(detail.assign(capital=capital, scenario=scenario, rule=rule))
    for event in actions:
        event['held_paths'] = counts[event['day'], event['symbol']]
    if len(results) != 27:
        raise ValueError('Incomplete account set')
    sources = {**lab.SNAPSHOT, **exit_events.CN46, 'CN14.lock.json': lab.forward.fingerprint()}
    return dict(sources=sources, actions=actions, results=results), pd.concat(records, ignore_index=True)


if __name__ == '__main__':
    print(len(pool_clock.archive('etf_funding', audit)['results']), 'paths')
