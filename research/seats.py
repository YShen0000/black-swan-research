"""CN25: test fixed ETF budgets against actual lots and two independent windows."""
import json
import math

import pandas as pd

from . import intraday, lab
from .freeze import ETFS, ROOT, digest
from .model import fee


TAPE = 'fa81afc3fd207bd1de8a260c00acc4ed8dc7a63dba667f5bc491b908fc504121'


def target(bar, budget):
    if not bar or bar.suspended or not 0 < bar.close < math.inf:
        return None, 0
    lot = round(bar.close*100, 2)
    return lot, 100*int(round(budget*100)//round(lot*100))


def targets(bars, signal):
    return {(symbol, capital, weight): target(bars.get(signal, {}).get(symbol), capital*weight//100)
            for symbol in ETFS for capital in lab.CAPITALS for weight in (10, 30, 50)}


def check(day, symbol, bar, bounds, requested, budget, quotes, reference, rate):
    if not requested:
        return 0, 'zero_lot', 0.
    if not bar or bar.suspended or not 0 < bar.low <= bar.open <= bar.high < math.inf:
        return 0, 'no_bar', 0.
    if bar.split != 0:
        return 0, 'conversion', 0.
    if not bounds or not 0 < bounds[0] <= bar.open <= bounds[1] < math.inf:
        return 0, 'no_bounds', 0.
    mark = reference.get((day, symbol))
    if requested > 0 and mark is not None and not bar.low-.0005 <= mark <= bar.high+.0005:
        return 0, 'range', 0.
    window = quotes.get((day, symbol, requested < 0))
    if window and (window[0] < bar.low-.0005 or window[1] > bar.high+.0005):
        return 0, 'range', 0.
    qty, price, status, reserved = intraday.match(day, symbol, requested, *bounds, budget, quotes, reference, rate)
    amount = abs(qty)*price
    cost = fee(day, symbol, amount, qty < 0, 1) if qty else 0.
    if (qty % 100 or abs(qty) > abs(requested) or qty*requested < 0 or reserved > budget+1e-7
            or (qty > 0 and amount+cost > reserved+1e-7) or (qty and abs(qty)*100 > window[3]*rate)):
        raise ValueError(f'Invalid execution: {day} {symbol}')
    return abs(qty), status, cost


def audit():
    calendar, _, bars, _, limits = lab.load()
    pairs = [(prev, day) for prev, day in zip(calendar, calendar[1:])
             if day >= '20180101' and prev[:6] != day[:6]]
    if len(pairs) != 108 or len({day[:6] for _, day in pairs}) != 108 or any(prev >= day for prev, day in pairs):
        raise ValueError('Unexpected execution months')
    tape = ROOT/'cache'/lab.validation.DEVELOPMENT_END/'cn05.parquet'
    if digest(tape) != TAPE:
        raise ValueError('Changed minute snapshot')
    quotes, reference, windows = intraday.windows(tape, [day for _, day in pairs], bars)
    rows = []
    for signal, day in pairs:
        plan = targets(bars, signal)
        changed = {symbol: bar._replace(close=bar.close*3) for symbol, bar in bars[day].items()}
        if plan != targets({signal: bars[signal]}, signal) or plan != targets({signal: bars[signal], day: changed}, signal):
            raise ValueError('Target depends on future observations')
        for symbol in ETFS:
            bar = bars[day].get(symbol)
            bounds = limits.get((day, symbol))
            for capital in lab.CAPITALS:
                for weight in (10, 30, 50):
                    budget = capital*weight//100
                    lot, qty = plan[symbol, capital, weight]
                    if lot and not qty*lot/100 <= budget+1e-7 < (qty+100)*lot/100:
                        raise ValueError('Lot sizing mismatch')
                    for rate in (5, 1):
                        row = dict(signal=signal, day=day, symbol=symbol, capital=capital, weight=weight,
                                   rate=rate, budget=budget, lot=lot, requested=qty, bounds=bounds is not None,
                                   zero=lot is not None and not qty, short=lot is not None and qty*lot < 90*budget-1e-7)
                        reason = 'no_signal' if not lot else 'zero_lot' if not qty else 'rounding' if row['short'] else ''
                        for side, request in [('buy', qty), ('sell', -qty)]:
                            filled, status, cost = check(day, symbol, bar, bounds, request, budget, quotes, reference, rate)
                            passed = bool(lot and filled*lot >= 90*budget-1e-7)
                            if not passed and not reason:
                                reason = side+'_'+status
                            row.update({side: filled, side+'_status': status, side+'_fee': cost, side+'_ok': passed})
                        rows.append(dict(**row, both=row['buy_ok'] and row['sell_ok'], failure=reason))
    data = pd.DataFrame(rows)
    keys = ['capital','weight','rate','symbol']
    if data.duplicated([*keys,'day']).any() or data.both.ne(data.failure.eq('')).any():
        raise ValueError('Invalid seat ledger')
    results = []
    for values, group in data.groupby(keys):
        early = group.day < '20220101'
        results.append(dict(**dict(zip(keys, values)), months=len(group), bounds=int(group.bounds.sum()),
                            zero=int(group.zero.sum()), short=int(group.short.sum()), buy=int(group.buy_ok.sum()),
                            sell=int(group.sell_ok.sum()), both=int(group.both.sum()), candidate=bool(group.both.sum() >= 103),
                            early=int(group.both[early].sum()), late=int(group.both[~early].sum()),
                            ex2020=int(group.both[~group.day.str.startswith('2020')].sum()),
                            fees=round(float(group.buy_fee.sum()), 2), failures=group.failure[group.failure.ne('')].value_counts().to_dict()))
    path = ROOT/'seats.csv'
    data.to_csv(path, index=False)
    report = dict(inputs=lab.SNAPSHOT | {'cn05.parquet': TAPE}, windows=windows, rows=results, csv_sha256=digest(path))
    (ROOT/'seats.json').write_text(json.dumps(report, allow_nan=False, indent=2))
    print(pd.DataFrame(results).query('weight == 30 and rate == 5').to_string(index=False))


if __name__ == '__main__':
    audit()
