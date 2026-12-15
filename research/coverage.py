"""Offline CN24 stock-day and event inventory. Does not compute or select returns."""
import argparse
import json
from pathlib import Path

import pandas as pd

from . import lab
from .forward import checksum
from .freeze import STOCK, digest


SUPPLEMENTS = {
    'cn09/limits.parquet': '3af45e359be1ba13d94352aa387cf9123efaa90c238d91b8e872677140b5f1ef',
    'cn10/limits.parquet': 'f852a5f62028f0a45666c0f66954c4e354331dc24088386a14051884c3e4c401',
}
EXTERNAL = {
    'suspension.parquet': '18bb4e3b83d0a7e039000d37de1ed3f4ac93c81248cdd7291f04fe26e9bd0fdb',
    'status_change.parquet': 'caa628b86c23a8365b2b14614ae77fda349fc5ffe65f76c33386e8ff3f5d2e8d',
    'dividends.parquet': '175bb25468f076bd1311ed2d11c4fb0ebc57de224524a82e14e80838a1579808',
}


def stock_days(meta):
    calendar = meta['calendar']
    if sorted(set(calendar)) != calendar or sorted(meta['st']) != calendar:
        raise ValueError('Calendar and risk flags must cover the same dates')
    rows = []
    for year, pool in meta['pools'].items():
        prior = max(day for day in calendar if day.startswith(str(int(year)-1)))
        symbols = pool['stocks']
        if (pool['asof'] != prior or len(symbols) != 80 or len(set(symbols)) != 80
                or any(not STOCK.fullmatch(symbol) or symbol[:6] in meta['st'][prior] for symbol in symbols)):
            raise ValueError(f'Invalid annual membership: {year}')
        for day in calendar:
            if day.startswith(year):
                flagged = set(meta['st'][day])
                rows.extend((day, symbol, symbol[:6] in flagged) for symbol in symbols)
    return pd.DataFrame(rows, columns=['day', 'symbol', 'flag']).set_index(['day', 'symbol'])


def events(folder, name):
    records = pd.read_parquet(folder/name)
    records.symbol = records.symbol + '.' + records.exchange
    return records


def audit(external):
    folder = lab.ROOT/'cache'/lab.validation.DEVELOPMENT_END
    for root, files in [(folder, lab.SNAPSHOT | SUPPLEMENTS), (external, EXTERNAL)]:
        for name, expected in files.items():
            if digest(root/name) != expected:
                raise ValueError(f'Input changed: {name}')
    meta = json.loads((folder/'cn01.json').read_text())
    grid = stock_days(meta)
    keys = ['day', 'symbol']
    daily = pd.read_parquet(folder/'cn01.parquet', columns=keys+['st','suspended','close','dividend'])
    daily = daily.set_index(keys).reindex(grid.index)
    present = daily.close.notna()
    if not daily.st[present].eq(grid.flag[present]).all():
        raise ValueError('Stock-day warning mismatch')
    halts = events(external, 'suspension.parquet')
    halts = halts[halts.suspension_type.isin(['full-day', 'pre-market'])]
    known = set(zip(halts.date.dt.strftime('%Y%m%d'), halts.symbol))
    recent = json.loads((folder/'recent_halts.json').read_text())
    known.update((day, symbol) for day, symbols in recent.items() for symbol in symbols)
    halted = grid.index.isin(known) | daily.suspended.eq(True)
    limits = pd.concat([pd.read_parquet(folder/name) for name in ['limits.parquet', *SUPPLEMENTS]])
    limits = limits.drop_duplicates().set_index(keys).reindex(grid.index)
    valid = limits.down_limit.gt(0) & limits.up_limit.gt(limits.down_limit) & limits.up_limit.lt(float('inf'))
    eligible = present & ~grid.flag & ~halted
    grid['expected'] = 1
    grid['absent'] = ~present
    grid['halt_absent'] = ~present & halted
    grid['unexplained'] = ~present & ~halted
    grid['candidate'] = eligible
    grid['bounds'] = eligible & valid
    grid['no_bounds'] = eligible & ~valid
    grid['raw_outside'] = grid.bounds & ~daily.close.between(limits.down_limit, limits.up_limit)
    grid['out_of_bounds'] = grid.bounds & ~daily.close.between(limits.down_limit.round(2), limits.up_limit.round(2))
    annual = grid.groupby(grid.index.get_level_values('day').str[:4]).sum()
    print(annual.to_string(), '\nTotal:', annual.sum().to_dict())
    missing = grid[grid.unexplained]
    print('No matching halt by symbol:', missing.groupby(level='symbol').size().to_dict())
    parts = sorted(folder.glob('stock-*.parquet'))
    if checksum({path.name: digest(path) for path in parts}) != 'd8848fcd46a03ed1adc156688ff00bc823eb7264370284dc9e6d99527d262b93':
        raise ValueError('Raw stock daily inputs changed')
    raw = pd.concat(pd.read_parquet(path) for path in parts)
    filtered = raw.set_index(keys)[['volume','turnover']].reindex(missing.index).astype(float)
    print('No matching halt:', len(missing), 'warning overlap', int(missing.flag.sum()),
          'missing raw data', int(filtered.isna().any(axis=1).sum()),
          'nonpositive turnover/volume', int(filtered.le(0).any(axis=1).sum()))
    history = events(external, 'status_change.parquet')
    members = {(year, symbol) for year, pool in meta['pools'].items() for symbol in pool['stocks']}
    mapped = history[history.symbol.isin({symbol for _, symbol in members})]
    listed = mapped[mapped.status.eq('上市')].groupby('symbol').date.min().dt.strftime('%Y%m%d').to_dict()
    print('Status through', history.date.max().date(), 'entries', mapped.status.value_counts().to_dict(),
          'unverified pool starts', sorted((year, symbol) for year, symbol in members
                                         if listed.get(symbol, '99999999') > meta['pools'][year]['asof']))
    for status in ['退市整理期', '终止上市']:
        print(status, 'in pool year', sum((str(row.date.year), row.symbol) in members
                                         for row in mapped[mapped.status.eq(status)].itertuples()))
    dividends = events(external, 'dividends.parquet')
    cutoff = dividends.ann_date.max()

    def in_pool(dates):
        return pd.Series([(year, symbol) in members for year, symbol in zip(dates.dt.strftime('%Y'), dividends.symbol)],
                         index=dividends.index)

    announcements = dividends[in_pool(dividends.ann_date)]
    cash = dividends[in_pool(dividends.ex_date) & dividends.ex_date.le(cutoff) & dividends.cash_dividend_ratio.gt(0)]
    groups = cash.groupby(['symbol', 'ex_date']).cash_dividend_ratio
    print('Through', cutoff.date(), 'announcement rows', len(announcements), 'without ex date',
          int(announcements.ex_date.isna().sum()), 'positive cash rows by ex year', len(cash),
          'unique ex keys', groups.ngroups, 'conflicting amounts', int(groups.nunique().gt(1).sum()),
          'announcement on/after ex date', int(cash.ann_date.ge(cash.ex_date).sum()))
    amounts = groups.max().reset_index()
    amounts['day'] = amounts.ex_date.dt.strftime('%Y%m%d')
    matched = amounts.join(daily.dividend, on=keys, validate='1:1')
    print('No ex-day bar', int(matched.dividend.isna().sum()), 'same-day amount mismatch',
          int((matched.cash_dividend_ratio-matched.dividend).abs().gt(1e-8).sum()))
    universe = dividends[dividends.symbol.isin(grid.index.get_level_values('symbol').unique())
                         & dividends.ex_date.between(pd.Timestamp(meta['calendar'][0]), cutoff)
                         & dividends.cash_dividend_ratio.gt(0)]
    repeated = universe[universe.duplicated(['symbol','ex_date'], keep=False)]
    flagged = repeated.groupby(['symbol', 'ex_date']).cash_dividend_ratio.agg(['size', 'max', 'sum']).reset_index()
    flagged['day'] = flagged.ex_date.dt.strftime('%Y%m%d')
    flagged['pool'] = pd.MultiIndex.from_frame(flagged[keys]).isin(grid.index)
    prices = pd.read_parquet(folder/'cn01.parquet', columns=keys+['close','adj_factor','split','dividend'])
    prices = prices[prices.symbol.isin(flagged.symbol)].sort_values(['symbol','day'])
    prior = prices.groupby('symbol').close.shift()
    prices['implied'] = prior*(1-(1+prices.split)/prices.adj_factor)
    evidence = flagged.merge(prices, how='left', on=keys, validate='1:1')
    print('Repeated ex dates including prior history (diagnostic only, never auto-sum)')
    print(evidence[keys+['pool','size','max','sum','dividend','implied']].to_string(index=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--external', type=Path, required=True)
    audit(parser.parse_args().external)
