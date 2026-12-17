"""CN57: replace equity selections only; preserve P0 target class budgets."""
import json

import numpy as np
import pandas as pd

from . import exit_events, pool_backtest as pool, pool_budget, pool_clock, pool_rank, rank_pairs, sector
from .freeze import ROOT, digest
from .run import metrics


CN56 = 'b3ee488dc5be42ca473bbe2ba272b67eae833acbd6ea2bef52368c04d3321c9a'
TOP_MONTHS = ('202508', '202509', '202606')


def opportunities(base, ranked):
    result = {}
    for day, target in base.items():
        options = sorted(set(ranked[day]).intersection(pool.STOCK_ETFS))
        chosen = [symbol for symbol in target if symbol in pool.STOCK_ETFS]
        if 0 < len(chosen) < len(options):
            result[day] = (options, len(chosen), sum(target[symbol] for symbol in chosen))
    return result


def plans(base, choices):
    yield 'J', base
    rng = np.random.Generator(np.random.PCG64(20261215))
    for index in range(200):
        plan = base.copy()
        for day, (options, count, weight) in choices.items():
            selected = options if not index else rng.choice(options, size=count, replace=False).tolist()
            fixed = {symbol: value for symbol, value in base[day].items() if symbol not in pool.STOCK_ETFS}
            plan[day] = {**fixed, **dict.fromkeys(selected, weight/len(selected))}
        yield f'random-{index:03}' if index else 'E', plan


def without_best(account):
    returns = account.daily.wealth.pct_change(fill_method=None).iloc[1:]
    months = returns.index.str[:6]
    if not set(TOP_MONTHS).issubset(months):
        raise ValueError('Missing concentration period')
    kept = returns[~months.isin(TOP_MONTHS)]
    annual, drawdown = metrics(kept, len(kept)/242)
    return dict(days=len(kept), cagr=annual, dd=drawdown)


def check(accounts, draws, removed):
    failed = ['random:'+field for field in draws['failed']]
    for scenario, rules in accounts.items():
        leader, equal = rules['J']['full'], rules['E']['full']
        if leader['cagr'] <= equal['cagr']:
            failed.append(scenario+':cagr')
        if leader['dd'] > equal['dd']:
            failed.append(scenario+':dd')
        for field in ('exposure', 'stock'):
            if abs(leader[field]-equal[field]) > .02 + 1e-12:
                failed.append(scenario+':'+field)
    normal = accounts['base']
    wins = sum(normal['J'][name]['total'] > normal['E'][name]['total'] for name in pool.CRISES)
    if wins < 3:
        failed.append('base:crises')
    if removed['J']['cagr'] <= removed['E']['cagr']:
        failed.append('base:top3')
    return failed, wins


def audit():
    source = ROOT/'pool_rank.json'
    if digest(source) != rank_pairs.CN55 or digest(ROOT/'rank_pairs.json') != CN56:
        raise ValueError('Unexpected CN55 or CN56 archive')
    prior = json.loads(source.read_bytes())
    if digest(ROOT/'rank_pairs.csv') != json.loads((ROOT/'rank_pairs.json').read_bytes())['csv_sha256']:
        raise ValueError('CN56 pairs changed')
    pairs = pd.read_csv(ROOT/'rank_pairs.csv', dtype={'signal': str})
    results, paths = {}, []
    for capital, original, saved, _, _, replay, _, bars in exit_events.inputs():
        base = original['P0']
        ranked, _ = pool_rank.choices(base, saved, bars)
        choices = opportunities(base, ranked)
        expected = pairs.loc[(pairs.capital == capital) & (pairs.group == 'equity'), 'signal'].unique()
        if list(choices) != list(expected):
            raise ValueError('CN56 opportunity dates differ')
        accounts, removed, trials = {key: {} for key in pool.SCENARIOS}, {}, []
        for name, plan in plans(base, choices):
            pool_rank.validate_plan(base, ranked, plan)
            random = name.startswith('random-')
            for scenario in (('base',) if random else pool.SCENARIOS):
                account = replay(capital, scenario, plan)
                if scenario == 'base':
                    trials.append(pool_rank.path_result(name, capital, account))
                    if not random:
                        removed[name] = without_best(account)
                if not random:
                    sections = pool_budget.sections(account)
                    if name == 'J' and sections != prior['results'][str(capital)]['accounts'][scenario]['J']:
                        raise ValueError('P0 reference changed')
                    accounts[scenario][name] = sections
        draws = sector.rank_checks(pd.DataFrame(trials), controls=('E',))[0]
        if draws['paths'] != 199:
            raise ValueError('Incomplete random paths')
        failed, wins = check(accounts, draws, removed)
        results[str(capital)] = dict(accounts=accounts, draws=draws, removed=removed, choices=len(choices), failed=failed, wins=wins)
        paths.extend(trials)
    sources = {**prior['sources'], 'pool_rank.json': rank_pairs.CN55, 'rank_pairs.json': CN56}
    return dict(sources=sources, results=results, passed=all(not row['failed'] for row in results.values())), pd.DataFrame(paths)


if __name__ == '__main__':
    print(pool_clock.archive('equity_rank', audit)['passed'])
