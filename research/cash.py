"""CN23: post-trade cash reconciliation for the frozen ETF lab, never a signal input."""
from collections import defaultdict

import numpy as np
import pandas as pd


BUCKETS = ('initial', 'policy', 'missing', 'below_lot', 'rounding', 'odd', 'waiting',
           'budget', 'blocked', 'execution', 'dividends', 'fees')


def cash_bridge(plan, rejected, delay, daily, orders, holdings, bars):
    days = daily.index.tolist()
    book, tickets = defaultdict(dict), defaultdict(list)
    for row in holdings.itertuples():
        book[row.day][row.symbol] = row
    for order in orders.itertuples():
        tickets[order.day].append(order)
    output, shortfalls = [], defaultdict(float)
    nav = daily.wealth.iloc[0]
    totals = dict.fromkeys(BUCKETS, 0.)
    totals['initial'] = nav
    signal = ''
    pending, reference, below = {}, {}, {}
    for index, account in enumerate(daily.iloc[1:].itertuples(), 1):
        day, prior = account.Index, days[index-1]
        decision = days[index-delay] if index >= delay else None
        if decision in plan:
            signal = decision
            nav = daily.wealth.iloc[index-1]
            weights = plan[signal]
            totals = dict.fromkeys(BUCKETS, 0.)
            totals['missing' if signal in rejected else 'policy'] = nav*(1-sum(weights.values()))
            pending, reference, below = {}, {}, {}
            for symbol in sorted(set(weights) | set(book[prior])):
                held = book[prior].get(symbol)
                price = held.mark if held else bars[prior][symbol].close
                reference[symbol] = price
                amount = nav*weights.get(symbol, 0.)
                target = int(amount/price/100)*100
                if amount and not target:
                    below[symbol] = amount
                    totals['below_lot'] += amount
                else:
                    totals['rounding'] += amount-target*price
                have = held.qty if held else 0
                request = target-have
                if target and have % 100:
                    whole = int(request/100)*100
                    totals['odd'] += (request-whole)*price
                    request = whole
                if request:
                    pending[symbol] = request
        for symbol in pending:
            bar = bars[day].get(symbol)
            if bar and bar.split:
                raise ValueError(f'Unresolved split during execution: {day} {symbol}')
        for order in tickets[day]:
            symbol = order.symbol
            if order.signal != signal:
                raise ValueError(f'Unexpected order signal: {day} {symbol}')
            if order.status == 'below_lot':
                if symbol not in below or order.qty or order.requested:
                    raise ValueError(f'Invalid below-lot record: {day} {symbol}')
                continue
            if pending.pop(symbol, None) != order.requested:
                raise ValueError(f'Unexplained request: {day} {symbol}')
            price = reference[symbol]
            totals['execution'] += order.qty*(price-order.price)
            totals['fees'] -= order.cost
            if order.requested > 0:
                submitted = order.buy_submitted if order.status in ('cash','partial','filled','guard','limit') else order.requested
                totals['budget'] += (order.requested-submitted)*price
                totals['blocked'] += (submitted-order.qty)*price
            elif order.qty != order.requested:
                pending[symbol] = order.requested-order.qty
        if sum(qty > 0 for qty in pending.values()) != account.deferred:
            raise ValueError(f'Unexplained buy delay: {day}')
        totals['dividends'] += account.dividends
        values = totals.copy()
        for symbol, quantity in pending.items():
            values['waiting' if quantity > 0 else 'blocked'] += quantity*reference[symbol]
        for symbol, amount in below.items():
            shortfalls[symbol] += amount/nav
        difference = sum(values.values())-account.cash
        if not np.isfinite(difference) or abs(difference) >= .001:
            raise ValueError(f'Cash bridge does not reconcile: {day} {difference}')
        output.append(dict(day=day, signal=signal, anchor_nav=nav, wealth=account.wealth, cash=account.cash,
                           error=difference, **values, **{'below_'+symbol: amount for symbol, amount in below.items()}))
    detail = pd.DataFrame(output)
    for symbol in shortfalls:
        column = 'below_'+symbol
        detail[column] = detail[column].fillna(0.)
    shares = detail[list(BUCKETS)].div(detail.anchor_nav, axis=0)
    actual = detail.cash/detail.wealth
    shares['denominator'] = actual-detail.cash/detail.anchor_nav
    detail['denominator_ratio'] = shares.denominator
    if not np.allclose(shares.sum(axis=1), actual, rtol=0, atol=1e-10):
        raise ValueError('Cash shares do not reconcile')
    summary = dict(components=shares.mean().to_dict(), days=len(detail), max_error=detail.error.abs().max(),
                   below={symbol: total/len(detail) for symbol, total in shortfalls.items()})
    return summary, detail
