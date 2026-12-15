"""CN15: stock participation versus index trend, with post-replay warning labels."""
import numpy as np
import pandas as pd

from .direction import EQUITY
from .model import BENCH

STRATEGIES = {
    'BT': ('个股广度择时', '至少 60 只有效且过半站上 200 日均线，持有六成沪深 300 ETF，否则空仓。'),
    'IT': ('指数趋势择时', '沪深 300 ETF 高于 200 日均线则持有六成，否则空仓。'),
    'BV': ('广度控制权益', '个股广度未通过时将 V 的股票 ETF 换为现金，不改变国债、黄金目标。'),
    'IV': ('指数控制权益', '指数趋势未通过时将 V 的股票 ETF 换为现金，不改变国债、黄金目标。'),
}


def targets(panel, manifest, plans):
    adjusted = panel.close * panel.adj_factor.groupby(level='symbol').cumprod()
    valid = ~panel.suspended & ~panel.st & adjusted.gt(0) & np.isfinite(adjusted)
    prices = adjusted.where(valid).unstack().reindex(manifest['calendar'])
    result = {key: {} for key in STRATEGIES}
    signals = []
    for day, weights in plans['V'].items():
        year = str(int(day[:4]) + int(day[4:6] == '12'))
        pool = manifest['pools'][year]
        if pool['asof'] > day:
            raise ValueError('Future breadth membership')
        window = prices.loc[:day, pool['stocks']].tail(200)
        eligible = (window.count() >= 195) & window.iloc[-1].notna()
        count = int(eligible.sum())
        above = int((eligible & (window.iloc[-1] > window.mean())).sum())
        broad = count >= 60 and 2 * above > count
        trend = bool(plans['T'][day])
        equity = sum((weight for symbol, weight in weights.items() if symbol in EQUITY), 0.)
        signals.append(dict(signal=day, pool_asof=pool['asof'], eligible=count, above=above,
                            broad=broad, trend=trend, equity=equity))
        for prefix, allow in [('B', broad), ('I', trend)]:
            result[prefix+'T'][day] = {BENCH: .6} if allow else {}
            result[prefix+'V'][day] = {symbol: weight for symbol, weight in weights.items()
                                      if allow or symbol not in EQUITY}
    return result, pd.DataFrame(signals)


def outcomes(signals, panel, calendar):
    market = panel.xs(BENCH, level='symbol').reindex(calendar)
    closes = market.close * market.adj_factor.cumprod()
    if not np.isfinite(closes).all() or not closes.gt(0).all():
        raise ValueError('Incomplete benchmark for warning labels')
    table = signals.copy()
    table['until'] = table.signal.shift(-1)
    table['low_return'] = [closes.loc[start:end].iloc[1:].min()/closes.at[start]-1
                           for start, end in zip(table.signal, table.until) if pd.notna(end)] + [np.nan]
    table['risk'] = table.low_return.astype('Float64') <= -.05
    return table


def warnings(table):
    labeled = table[table.risk.notna() & (table.eligible >= 60)]
    year = labeled.until.str[:4]
    results = {}
    for name, sample in [('full', labeled), ('early', labeled[year < '2022']),
                         ('late', labeled[year >= '2022']), ('ex2020', labeled[year != '2020'])]:
        row = dict(months=len(sample), events=int(sample.risk.sum()))
        for key in ('broad','trend'):
            closed = ~sample[key]
            row[key] = dict(hits=int((closed & sample.risk).sum()), false=int((closed & ~sample.risk).sum()),
                            misses=int((~closed & sample.risk).sum()))
        row['passed'] = (row['broad']['hits'] >= row['trend']['hits'] + int(name == 'full')
                         and row['broad']['false'] <= row['trend']['false'])
        results[name] = row
    return results


def checks(table, summary, omissions, minutes):
    periods = warnings(table)
    failed_coverage = int((table.eligible < 60).sum())
    accounts = []
    for capital, group in summary.groupby('capital'):
        rows = group.set_index('id')
        annual = omissions[omissions.capital == capital].pivot(index='excluded', columns='id', values='cagr')
        failed = []
        for candidate, base in [('BT','IT'), ('BT','C'), ('BV','IV'), ('BV','V')]:
            pair = f'{candidate}/{base}'
            for field in ('cagr','early_cagr','late_cagr','ex2020_cagr','stress_cagr','delay_cagr'):
                if not rows.at[candidate,field] >= rows.at[base,field]:
                    failed.append(f'{pair}:{field}')
            if not rows.at[candidate,'dd'] < rows.at[base,'dd']:
                failed.append(f'{pair}:dd')
            if candidate == 'BV' and (len(annual) != 8 or not annual.BV.ge(annual[base]).all()):
                failed.append(f'{pair}:omission')
        for field in ('dd','stress_dd','delay_dd'):
            if not rows.at['BV',field] <= .15:
                failed.append(f'BV:{field}')
        for cap in (5, 1):
            paths = [row for row in minutes if row['capital'] == capital and row['id'] == 'BV' and row['cap_pct'] == cap]
            if len(paths) != 1 or paths[0]['missing'] or not paths[0]['dd'] <= .15:
                failed.append(f'BV:minutes_{cap}')
        accounts.append(dict(capital=int(capital), failed=failed))
    accepted = (set(summary.capital) == {10000,100000,1000000} and failed_coverage == 0
                and all(row['passed'] for row in periods.values()) and not any(row['failed'] for row in accounts))
    return dict(periods=periods, coverage_failures=failed_coverage, accounts=accounts, accepted=accepted)
