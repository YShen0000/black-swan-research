"""CN54: isolate the sizing impact of the CN53 variance blend at execution."""
import json

import numpy as np
import pandas as pd

from . import exit_events, lab, pool_backtest as pool, pool_budget, pool_clock, pool_risk, risk_forecast
from .freeze import ROOT, digest


CN51 = '23015742c7f22b9bbd3b4f1cec1f3b545986ed177984838aa641ee05414ecc8e'


def resize(history, symbols):
    if not symbols:
        return {}
    if len(history) != 61 or len(symbols) > 2:
        raise ValueError('Unexpected sizing window or selection')
    returns = pool_risk.theoretical(list(history), history, dict.fromkeys(symbols, .5)).constant
    risk = np.sqrt((pool_risk.volatility(returns[-20:])**2 + pool_risk.volatility(returns)**2)/2)
    if risk <= 0:
        raise ValueError('Zero nominal variance')
    return dict.fromkeys(symbols, .5 * min(1., .1/risk))


def alternative(base, bars):
    predictions = risk_forecast.predict(base, bars)
    dates = list(bars)
    result = {}
    for day, weights in base.items():
        history = dates[:dates.index(day)+1][-61:]
        target = resize({date: bars[date] for date in history}, tuple(weights))
        if weights:
            expected = min(.5, next(iter(weights.values())) * .1/predictions.at[day, 'blend'])
            if not all(abs(weight-expected) < 1e-12 for weight in target.values()):
                raise ValueError('Sizing does not reconcile with CN53 forecast')
        result[day] = target
    return result


def monthly(wealth, plan):
    returns = wealth.pct_change(fill_method=None).iloc[1:]
    grouped = returns.groupby(returns.index.str[:6])
    realized = grouped.agg(pool_risk.volatility)
    if (list(realized.index) != list(pd.period_range('2018-01','2026-12',freq='M').strftime('%Y%m'))
            or wealth.index[-1] != '20261215' or list(plan) != [wealth.index[0], *grouped.apply(lambda part: part.index[-1]).iloc[:-1]]):
        raise ValueError('Different signal or holding calendar')
    return pd.DataFrame(dict(target=[sum(weights.values()) for weights in plan.values()],
                             realized=realized.to_numpy(), net=((1+returns).groupby(returns.index.str[:6]).prod()-1).to_numpy()),
                        index=pd.Index(plan, name='signal'))


def breaches(realized):
    complete = realized.iloc[:-1]
    return dict(months=len(complete), over10=int((complete > .1).sum()), over20=int((complete > .2).sum()),
                peak=float(complete.max()), peak_signal=complete.idxmax())


def gate(rules, volatility, scenario):
    base, candidate = rules['P0'], rules['M']
    failed = []
    names = ['full']
    if scenario == 'base':
        names += ['early', 'late', 'ex2020', 'ex_bear']
    for name in names:
        if candidate[name]['dd'] > base[name]['dd'] or (name == 'full' and candidate[name]['dd'] == base[name]['dd']):
            failed.append(name+':dd')
        if candidate[name]['cagr'] < base[name]['cagr']:
            failed.append(name+':cagr')
    for key in ('exposure', 'stock'):
        if abs(candidate['full'][key]-base['full'][key]) > .02 + 1e-12:
            failed.append(key)
    for key in ('peak', 'over10'):
        if volatility['M'][key] > volatility['P0'][key]:
            failed.append(key)
    wins = sum(candidate[name]['total'] > base[name]['total'] for name in pool.CRISES)
    if scenario == 'base' and wins < 3:
        failed.append('crises')
    return dict(wins=wins, failed=failed)


def audit():
    path = ROOT/'pool_budget.json'
    if digest(path) != CN51:
        raise ValueError('Unexpected CN51 archive')
    prior = {(row['capital'], row['scenario']): row['rules']['P0'] for row in json.loads(path.read_bytes())['results']}
    results, details = [], []
    for capital, original, _, _, _, replay, _, bars in exit_events.inputs():
        base = original['P0']
        plans = {'P0': base, 'M': alternative(base, bars)}
        changed = [day for day in base if base[day] != plans['M'][day]]
        for scenario in pool.SCENARIOS:
            accounts = {key: replay(capital, scenario, plan) for key, plan in plans.items()}
            exit_events.check_prefix(accounts['P0'], accounts['M'], changed[0] if changed else max(bars))
            rules = {key: pool_budget.sections(account) for key, account in accounts.items()}
            if prior[capital, scenario] != rules['P0']:
                raise ValueError('Account differs from CN51')
            paths = {key: monthly(accounts[key].daily.wealth, plan) for key, plan in plans.items()}
            volatility = {key: breaches(values.realized) for key, values in paths.items()}
            info = dict(capital=capital, scenario=scenario)
            results.append(dict(**info, rules=rules, volatility=volatility, changed=len(changed),
                                **gate(rules, volatility, scenario)))
            rows = paths['P0'].add_prefix('P0_').join(paths['M'].add_prefix('M_'))
            rows['until'] = [*list(base)[1:], max(bars)]
            rows['symbols'] = [';'.join(weights) for weights in base.values()]
            details.append(rows.reset_index().assign(**info))
    sources = {**lab.SNAPSHOT, **exit_events.CN46, 'CN14.lock.json': lab.forward.fingerprint(), 'pool_budget.json': CN51}
    return dict(sources=sources, results=results, passed=all(not row['failed'] for row in results)), pd.concat(details, ignore_index=True)


if __name__ == '__main__':
    print(pool_clock.archive('risk_replay', audit)['passed'])
