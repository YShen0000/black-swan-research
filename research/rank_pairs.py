"""CN56: reconcile within-class selection and diagnose concentrated comparisons."""
import json
from statistics import median

import pandas as pd

from . import pool_clock
from .freeze import ROOT, digest
from .state_rules import STOCK_ETFS


CN55 = '483f5db198184b5028c177c90c991e0f462328fbdadafc346a616cdc08b661b3'
GROUPS = {'equity': STOCK_ETFS, 'defense': ('518880.SH', '511010.SH')}


def comparisons(leaders, gains, target):
    if len(leaders) != min(2, len(gains)) or list(gains)[:2] != leaders:
        raise ValueError('Expected P0 leaders in rank order')
    for group, symbols in GROUPS.items():
        members = [symbol for symbol in gains if symbol in symbols]
        for chosen in members:
            if chosen not in leaders:
                continue
            for other in members:
                if other not in leaders:
                    spread = gains[chosen] - gains[other]
                    yield dict(group=group, chosen=chosen, other=other, spread=spread,
                               contribution=target/len(leaders)*spread/len(members))


def summarize(pairs, group, choices):
    monthly = pairs.groupby('until').contribution.sum().sort_index()
    dates = monthly.index
    best = monthly.nlargest(3).index
    periods = {'full': monthly, 'early': monthly[dates < '20220101'], 'late': monthly[dates >= '20220101'],
               'top3': monthly.drop(best)}
    for year in range(2018, 2027):
        periods['omit'+str(year)] = monthly[~dates.str.startswith(str(year))]
    checks = {key: dict(months=len(values), mean=float(values.mean()) if len(values) else None)
              for key, values in periods.items()}
    for symbol in GROUPS[group]:
        remaining = pairs[(pairs.chosen != symbol) & (pairs.other != symbol)]
        checks[symbol] = dict(months=remaining.until.nunique(),
                              mean=float(remaining.contribution.sum()/len(monthly)) if len(remaining) else None)
    middle = median(monthly) if len(monthly) else None
    failed = [key for key, row in checks.items() if row['mean'] is None or row['mean'] <= 0]
    if middle is None or middle <= 0:
        failed.append('median')
    for key, minimum in [('full', 24), ('early', 8), ('late', 8)]:
        if checks[key]['months'] < minimum:
            failed.append(key+':coverage')
    return dict(checks=checks, positive=int((monthly > 0).sum()), median=middle, best=best.tolist(),
                contribution=float(monthly.sum()/choices), failed=failed)


def audit():
    path, detail = ROOT/'pool_rank.json', ROOT/'pool_rank.csv'
    if digest(path) != CN55 or digest(detail) != json.loads(path.read_bytes())['csv_sha256']:
        raise ValueError('CN55 archive mismatch')
    source = pd.read_csv(detail, dtype=str, keep_default_na=False)
    results, records = {}, []
    for capital, rows in source.groupby('capital'):
        if len(rows) != 108 or rows.iloc[-1].until != '20261215':
            raise ValueError('Unexpected CN55 calendar')
        complete = rows.iloc[:-1]
        choices = int((complete['count'].astype(int) > 2).sum())
        for row in complete.to_dict('records'):
            gains = {symbol: float(row['gain_'+symbol]) for symbol in row['ranked'].split(';') if symbol}
            leaders = row['leaders'].split(';') if row['leaders'] else []
            pairs = list(comparisons(leaders, gains, float(row['target'])))
            if not abs(sum(pair['contribution'] for pair in pairs)-float(row['selection'])) <= 1e-12:
                raise ValueError('CN55 attribution mismatch: '+row['signal'])
            records.extend(dict(capital=capital, signal=row['signal'], until=row['until'], **pair) for pair in pairs)
        results[capital] = dict(choices=choices)
    table = pd.DataFrame(records)
    for capital, result in results.items():
        for group in GROUPS:
            pairs = table[(table.capital == capital) & (table.group == group)]
            result[group] = summarize(pairs, group, result['choices'])
    passed = {group: all(not result[group]['failed'] for result in results.values()) for group in GROUPS}
    return dict(sources={'pool_rank.json': CN55}, results=results, passed=passed), table


if __name__ == '__main__':
    print(pool_clock.archive('rank_pairs', audit)['passed'])
