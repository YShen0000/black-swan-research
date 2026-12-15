"""CN16: reconcile opening-gap and open-to-close P&L after the primary replay."""
from collections import defaultdict
from math import ceil, isfinite

import numpy as np
import pandas as pd

PARTS = ['overnight', 'intraday', 'fees', 'unresolved', 'net']


def decompose(daily, holdings, orders, bars, gaps, drawdown):
    books, fills = defaultdict(dict), defaultdict(dict)
    for row in holdings.itertuples():
        books[row.day][row.symbol] = row
    for ticket in orders[orders.qty != 0].itertuples():
        if ticket.symbol in fills[ticket.day]:
            raise ValueError('Multiple opening fills for one symbol')
        fills[ticket.day][ticket.symbol] = ticket
    conflicts = {(issue['day'], issue['symbol']) for issue in gaps}
    previous = books[daily.index[0]]
    records, sources = [], []
    for day in daily.index[1:]:
        current, traded = books[day], fills[day]
        overnight = intraday = unresolved = dividends = fees = 0.
        uncertain = 0
        for symbol in sorted(previous.keys() | current.keys() | traded.keys()):
            before, after, order = previous.get(symbol), current.get(symbol), traded.get(symbol)
            bar = bars[day].get(symbol)
            old_qty = before.qty if before else 0
            new_qty = after.qty if after else 0
            opening_qty = round(old_qty * (1 + bar.split)) if bar else old_qty
            if opening_qty + (order.qty if order else 0) != new_qty:
                raise ValueError(f'Share movement mismatch: {day} {symbol}')
            mark_change = (after.value if after else 0.) - (before.value if before else 0.)
            distribution = old_qty * bar.dividend if bar else 0.
            dividends += distribution
            quoted = bar and not bar.suspended and isfinite(bar.open) and bar.open > 0
            if order:
                if not quoted or order.price != bar.open:
                    raise ValueError(f'Expected fill at open: {day} {symbol}')
                fees -= order.cost
            gap = move = pending = 0.
            if quoted:
                gap = opening_qty * bar.open - (before.value if before else 0.) + distribution
                move = new_qty * (bar.close - bar.open)
                if (before and before.stale) or (day, symbol) in conflicts:
                    pending, gap = gap, 0.
                    uncertain += 1
            else:
                pending = mark_change + distribution
                uncertain += 1
            overnight += gap
            intraday += move
            unresolved += pending
            if drawdown['peak'] < day <= drawdown['trough']:
                sources.append((symbol, gap, move, -order.cost if order else 0., pending, distribution))
        records.append((day, overnight, intraday, fees, unresolved, dividends, uncertain))
        previous = current
    result = pd.DataFrame(records, columns=['day', *PARTS[:-1], 'distributions', 'uncertain']).set_index('day')
    result['prior_nav'] = daily.wealth.shift()
    result['net'] = daily.wealth.diff()
    components = result[PARTS[:-1]].sum(axis=1, skipna=False)
    if (not np.isfinite(result).all().all() or not result.prior_nav.gt(0).all()
            or not np.allclose(result.distributions, daily.dividends.iloc[1:], rtol=0, atol=.001)
            or not np.allclose(components, result.net, rtol=0, atol=.001)):
        raise ValueError('Session P&L does not reconcile with the account')
    by_asset = pd.DataFrame(sources, columns=['symbol', *PARTS[:-1], 'distributions']).groupby('symbol').sum()
    by_asset['net'] = by_asset[PARTS[:-1]].sum(axis=1)
    original = {row['symbol']: row['pnl'] for row in drawdown['sources']}
    if (not np.isclose(by_asset.fees.sum(), original.pop('FEES'), rtol=0, atol=.001)
            or not np.isclose(by_asset.distributions.sum(), original.pop('DISTRIBUTIONS'), rtol=0, atol=.001)
            or not set(original).issubset(by_asset.index)
            or not np.allclose(by_asset.net - by_asset.fees - by_asset.distributions,
                               [original.get(symbol, 0.) for symbol in by_asset.index], rtol=0, atol=.001)):
        raise ValueError('Session attribution differs from peak-to-trough asset ledger')
    return result, by_asset.sort_values('net').reset_index()


def summarize(table, drawdown):
    path = table[(table.index > drawdown['peak']) & (table.index <= drawdown['trough'])]
    if not np.isclose(path.net.sum(), drawdown['trough_nav']-drawdown['peak_nav'], rtol=0, atol=.001):
        raise ValueError('Session drawdown does not reconcile')
    rows = {}
    for label, sample, initial in [('full', table, table.prior_nav.iloc[0]), ('drawdown', path, drawdown['peak_nav'])]:
        rows[label] = dict(days=len(sample), flagged=int(sample.uncertain.gt(0).sum()),
                           **(sample[PARTS].sum()/initial).to_dict())
    returns = table[PARTS].div(table.prior_nav, axis=0)
    worst = returns.net.idxmin()
    for label, sample in [('tail', returns), ('early', returns[returns.index < '20220101']),
                          ('late', returns[returns.index >= '20220101']),
                          ('ex2020', returns[~returns.index.str.startswith('2020')]),
                          ('ex_worst', returns.drop(worst)), ('clean', returns[table.uncertain == 0])]:
        selected = sample.nsmallest(ceil(len(sample)/20), 'net')
        if selected.empty:
            raise ValueError(f'Empty tail sample: {label}')
        rows[label] = dict(days=len(selected), flagged=int(table.loc[selected.index,'uncertain'].gt(0).sum()),
                           **selected.mean().to_dict())
    weakest = returns.nsmallest(5, 'net').rename_axis('day').reset_index().to_dict('records')
    return dict(periods=rows, worst=weakest)


def verdict(accounts):
    primary = [row for row in accounts if row['id'] == 'V']
    if sorted(row['capital'] for row in primary) != [10000, 100000, 1000000]:
        raise ValueError('Missing primary account in session audit')
    samples = [sample for row in primary for name, sample in row['sessions']['periods'].items() if name != 'full']
    if len(samples) != 21:
        raise ValueError('Missing session comparison')
    for side, other in [('overnight','intraday'), ('intraday','overnight')]:
        if all(sample[side] < min(0., sample[other]) for sample in samples):
            return side
    return 'mixed'
