"""CN55: isolate relative strength within the point-in-time ETF candidate set."""
import json
from itertools import combinations

import numpy as np
import pandas as pd

from . import exit_events, lab, pool_backtest as pool, pool_budget, pool_clock, risk_replay, sector
from .freeze import ROOT, digest
from .run import segments


def candidates(history, symbols):
    if len(history) != 200 or list(history) != sorted(history):
        raise ValueError('Expected 200 ordered market sessions')
    prices = {}
    for symbol in symbols:
        quotes = [bars.get(symbol) for bars in history.values()]
        if any(quote is None or quote.suspended for quote in quotes):
            raise ValueError('Invalid candidate window')
        values = np.array([(quote.close, quote.adj_factor) for quote in quotes])
        if not (np.isfinite(values) & (values > 0)).all():
            raise ValueError('Invalid candidate prices')
        prices[symbol] = values[:, 0] * values[:, 1].cumprod()
    qualified = {}
    for symbol, adjusted in prices.items():
        momentum = adjusted[-1]/adjusted[-121]-1
        if adjusted[-1] > adjusted.mean() and momentum > 0:
            qualified[symbol] = float(momentum)
    return dict(sorted(qualified.items(), key=lambda item: -item[1]))


def choices(base, saved, bars):
    dates = list(bars)
    ranked, records = {}, []
    for signal, group in saved.groupby('day', sort=True):
        symbols = group.loc[group.eligible, 'symbol']
        history = dates[:dates.index(signal)+1][-200:]
        if group.reset.any() or not symbols.is_unique:
            raise ValueError('Expected a complete CN46 decision')
        scores = candidates({day: bars[day] for day in history}, symbols)
        if list(scores)[:2] != list(base[signal]):
            raise ValueError(f'P0 leaders not reproduced: {signal}')
        ranked[signal] = scores
        records.extend(dict(signal=signal, symbol=symbol, momentum=value, eligible=True)
                       for symbol, value in scores.items())
    if list(ranked) != list(base):
        raise ValueError('Incomplete ranking calendar')
    return ranked, pd.DataFrame(records)


def opportunity(gains, weights):
    if (len(weights) != min(2, len(gains)) or not weights.keys() <= gains.keys() or
            len(set(weights.values())) > 1 or not np.isfinite(list(gains.values())).all()):
        raise ValueError('Unmatched ETF choice')
    total = sum(weights.values())
    chosen = sum(weight*gains[symbol] for symbol, weight in weights.items())
    equal = total * np.mean(list(gains.values())) if gains else 0.
    stock = pool.STOCK_ETFS
    matched = sum(weight * np.mean([gain for other, gain in gains.items() if (other in stock) == (symbol in stock)])
                  for symbol, weight in weights.items())
    pairs = np.array([total*(first+second)/2 for first, second in combinations(gains.values(), 2)])
    if (len(pairs) and abs(pairs.mean()-equal) > 1e-12) or (len(gains) <= 2 and abs(chosen-equal) > 1e-12):
        raise ValueError('Equal-weight identity failed')
    wins = int((pairs < chosen-1e-12).sum())
    losses = int((pairs > chosen+1e-12).sum())
    return dict(chosen=chosen, equal=equal, difference=chosen-equal, allocation=matched-equal,
                selection=chosen-matched, pairs=len(pairs), wins=wins, losses=losses, ties=len(pairs)-wins-losses)


def monthly(base, ranked, bars):
    dates = list(bars)
    rows = []
    for (signal, weights), end in zip(base.items(), [*list(base)[1:], dates[-1]]):
        window = dates[dates.index(signal):dates.index(end)+1]
        scores = ranked[signal]
        gains = {symbol: pool_budget.holding_return(bars, window, symbol) for symbol in scores}
        row = dict(signal=signal, until=end, count=len(scores), target=sum(weights.values()),
                   leaders=';'.join(weights), ranked=';'.join(scores), **opportunity(gains, weights))
        for symbol, score in scores.items():
            row['score_'+symbol] = score
            row['gain_'+symbol] = gains[symbol]
        rows.append(row)
    return pd.DataFrame(rows)


def summarize(rows):
    if rows.until.str[:6].tolist() != list(pd.period_range('2018-01','2026-12',freq='M').strftime('%Y%m')) or rows.until.iloc[-1] != '20261215':
        raise ValueError('Unexpected holding calendar')
    active = rows.iloc[:-1].query('count > 2')
    years = active.until.str[:4]
    groups = dict(full=active, early=active[years < '2022'], late=active[years >= '2022'],
                  ex2020=active[years != '2020'])
    groups.update({'omit'+str(year): active[years != str(year)] for year in range(2018, 2027)})
    result = {}
    for name, group in groups.items():
        if group.empty or not np.allclose(group.allocation+group.selection, group.difference, atol=1e-12, rtol=0):
            raise ValueError('Invalid opportunity group: '+name)
        result[name] = dict(months=len(group), positive=int((group.difference > 1e-12).sum()),
                            **group[['difference','allocation','selection']].mean().to_dict())
    return result


def validate_plan(base, ranked, plan):
    if list(base) != list(plan):
        raise ValueError('Signal calendar differs')
    for day, weights in plan.items():
        if (not weights.keys() <= ranked[day].keys() or abs(sum(weights.values())-sum(base[day].values())) > 1e-12
                or (len(ranked[day]) <= 2 and weights != base[day])):
            raise ValueError(f'Invalid ranking control at {day}')


def path_result(name, capital, account):
    daily, orders = account.daily, account.orders
    if (orders.signal >= orders.day).any() or (orders.qty % 100 != 0).any():
        raise ValueError('Unexpected execution or odd lot')
    years = (pd.Timestamp(daily.index[-1])-pd.Timestamp(daily.index[0])).days/365.25
    turnover = (orders.qty.abs()*orders.price).groupby(orders.day).sum()
    return dict(variant=name, capital=capital, cagr=account.cagr, dd=account.dd,
                turnover=float((turnover/daily.wealth.shift().loc[turnover.index]).sum()/years),
                trades=int(orders.qty.ne(0).sum()), missed=int(orders.qty.eq(0).sum()), fees=float(orders.cost.sum()),
                **segments(daily.wealth.pct_change(fill_method=None).iloc[1:]))


def check(theory, draws, accounts):
    failed = ['theory:'+name for name, row in theory.items() if row['difference'] <= 0]
    failed.extend('CN08:'+field for field in draws['failed'])
    for scenario in pool.SCENARIOS:
        rules = accounts[scenario]
        for key in ('E', 'P'):
            winner, control = rules['J']['full'], rules[key]['full']
            prefix = f'{scenario}:{key}:'
            if winner['cagr'] <= control['cagr']:
                failed.append(prefix+'cagr')
            if winner['dd'] > control['dd']:
                failed.append(prefix+'dd')
            if abs(winner['exposure']-control['exposure']) > .02 + 1e-12:
                failed.append(prefix+'exposure')
            if scenario == 'base' and sum(rules['J'][name]['total'] > rules[key][name]['total'] for name in pool.CRISES) < 3:
                failed.append(prefix+'crises')
    return failed


def audit():
    path = ROOT/'pool_budget.json'
    if digest(path) != risk_replay.CN51:
        raise ValueError('Unexpected CN51 archive')
    prior = {(row['capital'], row['scenario']): row['rules']['P0'] for row in json.loads(path.read_bytes())['results']}
    results, details = {}, []
    for capital, original, saved, _, _, replay, _, bars in exit_events.inputs():
        base = original['P0']
        ranked, diagnostics = choices(base, saved, bars)
        plans = dict(sector.rank_plans(base, diagnostics))
        if len(plans) != 202:
            raise ValueError('Incomplete controls')
        for plan in plans.values():
            validate_plan(base, ranked, plan)
        rows = monthly(base, ranked, bars)
        theory = summarize(rows)
        accounts, paths = {key: {} for key in pool.SCENARIOS}, []
        for name, plan in plans.items():
            random = name.startswith('random-')
            for scenario in (('base',) if random else pool.SCENARIOS):
                account = replay(capital, scenario, plan)
                if scenario == 'base':
                    paths.append(path_result(name, capital, account))
                if random:
                    continue
                sections = pool_budget.sections(account)
                if name == 'J' and sections != prior[capital, scenario]:
                    raise ValueError('P0 differs from CN51')
                accounts[scenario][name] = sections
                wealth = account.daily.wealth
                rows[scenario+'_'+name] = wealth.loc[rows.until].to_numpy()/wealth.loc[rows.signal].to_numpy()-1
        draws = sector.rank_checks(pd.DataFrame(paths))[0]
        results[str(capital)] = dict(theory=theory, choices=int(rows['count'].gt(2).sum()), accounts=accounts,
                                     draws=draws, paths=paths, failed=check(theory, draws, accounts))
        details.append(rows.assign(capital=capital))
    sources = {**lab.SNAPSHOT, **exit_events.CN46, 'CN14.lock.json': lab.forward.fingerprint(), 'pool_budget.json': risk_replay.CN51}
    return dict(sources=sources, results=results, passed=all(not row['failed'] for row in results.values())), pd.concat(details, ignore_index=True)


if __name__ == '__main__':
    print(pool_clock.archive('pool_rank', audit)['passed'])
