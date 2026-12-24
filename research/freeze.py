"""Freeze a local, reproducible FTShare research panel. No account access."""
import argparse
import hashlib
import json
import re
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent / 'output'
ETFS = ('510300.SH', '510500.SH', '159915.SZ', '510880.SH', '511010.SH', '518880.SH')
SECTORS = {'159928.SZ': '必选消费', '159929.SZ': '医药', '159930.SZ': '能源', '159931.SZ': '金融地产',
           '159936.SZ': '可选消费', '159939.SZ': '信息技术', '159944.SZ': '原材料'}
FUNDS = frozenset(ETFS).union(SECTORS)
STOCK = re.compile(r'(?:(?:600|601|603|605|688)\d{3}\.SH|(?:000|001|002|003|300|301)\d{3}\.SZ)')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def warnings(api, calendar, external, catalog):
    history = pd.read_parquet(external / 'risk_warning.parquet')
    flags = {date.strftime('%Y%m%d'): set(group.symbol) for date, group in history.groupby('date')}
    origins = {'parquet': 0, 'v6': 0, 'sdk': 0}
    recent = {}
    if catalog.is_file():
        database = sqlite3.connect(catalog.resolve().as_uri() + '?mode=ro', uri=True)
        try:
            for date, payload in database.execute("SELECT trade_date,payload FROM reference_snapshots "
                                                  "WHERE dataset_id='reference.risk_warning' ORDER BY revision_seq"):
                recent[date] = set(json.loads(payload)['st_codes'])
        finally:
            database.close()
    for day in calendar:
        if flags.get(day):
            origins['parquet'] += 1
        elif recent.get(day):
            flags[day] = recent[day]
            origins['v6'] += 1
        else:
            rows = api.risk_warning_stocks(date=day, page_size=200, all_pages=True)
            flags[day] = set(rows.stock_code)
            origins['sdk'] += 1
        if not flags[day]:
            raise ValueError(f'Missing risk status: {day}')
    return flags, origins


def universe(api, calendar, flags, folder):
    pools = {}
    for year in range(2017, int(calendar[-1][:4])):
        day = max(date for date in calendar if date.startswith(str(year)))
        path = folder / f'pool-{day}.json'
        if not path.exists():
            pages = api.stock_candlesticks_daily(trade_date=day, page_size=500, all_pages=True, raw=True)
            rows = pd.DataFrame([row for page in pages for row in page['data']['records']])
            if len(rows) != int(pages[0]['data']['total']) or rows.trade_code.duplicated().any():
                raise ValueError(f'Incomplete stock snapshot {day}')
            if not pd.to_datetime(rows.ts_millis, unit='ms').dt.strftime('%Y%m%d').eq(day).all():
                raise ValueError(f'Wrong snapshot date {day}')
            keep = rows.trade_code.str.fullmatch(STOCK) & ~rows.trade_code.str[:6].isin(flags[day])
            valid = rows[keep].copy()
            valid['turnover'] = valid.turnover.astype(float)
            top = valid.sort_values(['turnover', 'trade_code'], ascending=[False, True]).head(80)
            if len(top) != 80 or top.turnover.min() <= 0:
                raise ValueError(f'Insufficient stocks {day}')
            path.write_text(json.dumps(dict(asof=day, total=len(rows), eligible=len(valid), stocks=list(top.trade_code))))
        pools[str(year + 1)] = json.loads(path.read_text())
    return pools


def candles(api, symbols, begin, end, kind):
    frames = []
    chunk_start = pd.Timestamp(begin).date()
    final_day = pd.Timestamp(end).date()
    fetch = getattr(api, kind + '_candlesticks_batch')
    while chunk_start <= final_day:
        chunk_end = min(final_day, chunk_start + pd.Timedelta(days=330))
        start = pd.Timestamp(chunk_start, tz='Asia/Shanghai')
        stop = pd.Timestamp(chunk_end, tz='Asia/Shanghai') + pd.Timedelta(days=1)
        batches = fetch(symbols=symbols, interval_unit='Day', adjust_kind='none',
                        since_ts_millis=int(start.timestamp()*1000),
                        until_ts_millis=int(stop.timestamp()*1000)-1)
        if set(batches.symbol) != set(symbols):
            raise ValueError(f'Incomplete batch {chunk_start}: {set(symbols)-set(batches.symbol)}')
        for batch in batches.itertuples():
            if len(batch.items) != int(batch.total):
                raise ValueError(f'Truncated {batch.symbol} {chunk_start}')
            if batch.items:
                frame = pd.DataFrame(batch.items)[['ts_millis','open','high','low','close','volume','turnover']]
                frame['day'] = pd.to_datetime(frame.pop('ts_millis'), unit='ms').dt.strftime('%Y%m%d')
                frame['symbol'] = batch.symbol
                frames.append(frame)
        chunk_start = chunk_end + pd.Timedelta(days=1)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def freeze_halts(api, folder, calendar):
    path = folder / 'recent_halts.json'
    if path.exists():
        raise FileExistsError(path)
    halts = {}
    for day in calendar:
        if day <= '20260930':
            continue
        rows = api.suspension_list(trade_date=day, page_size=200, all_pages=True)
        halts[day] = sorted(rows.loc[rows.suspension_type.isin(['full-day', 'pre-market']), 'symbol'])
    path.write_text(json.dumps(halts, sort_keys=True))
    print('Additional suspension snapshots:', len(halts), digest(path))


def recent_dividend_rows(records, last_external_day):
    records = records.copy()
    records['day'] = pd.to_datetime(records.ex_dividend_date).dt.strftime('%Y%m%d')
    return records.loc[records.day > last_external_day,
                       ['symbol', 'day', 'cash_dividend_ratio', 'bonus_issue_ratio',
                        'bonus_issue_from_capital_reserves_ratio']]


def freeze(end, external, catalog, halts_only=False):
    import ftshare
    api = ftshare.market_api(timeout=45)
    folder = ROOT / 'cache' / end
    folder.mkdir(parents=True, exist_ok=True)
    path_daily = folder / 'cn01.parquet'
    manifest = folder / 'cn01.json'
    if halts_only:
        return freeze_halts(api, folder, json.loads(manifest.read_text())['calendar'])
    if manifest.exists() or path_daily.exists():
        raise FileExistsError('Snapshot already frozen. Run python3 -m research.run for replay.')
    calendar = list(map(str, api.trading_calendar(market='cn', start_date='20170101', end_date=end,
                                                 raw=True)['data']['trade_dates']))
    if calendar != sorted(set(calendar)) or calendar[-1] != end:
        raise ValueError('Specify a completed trading day as --end')
    flags, origins = warnings(api, calendar, external, catalog)
    print('ST days:', origins, flush=True)
    pools = universe(api, calendar, flags, folder)
    stocks = sorted(set().union(*(set(pool['stocks']) for pool in pools.values())))
    print('Unique annual candidates:', len(stocks), flush=True)
    parts = []
    for year in range(2017, int(end[:4])+1):
        begin, stop = f'{year}0101', min(f'{year}1231', end)
        for kind, symbols in [('etf', list(ETFS)), ('stock', stocks)]:
            for offset in range(0, len(symbols), 20):
                group = symbols[offset:offset+20]
                path = folder / f'{kind}-{year}-{offset}.parquet'
                if not path.exists():
                    candles(api, group, begin, stop, kind).to_parquet(path, index=False)
                parts.append(pd.read_parquet(path))
        print('Raw daily:', year, flush=True)
    panel = pd.concat(parts, ignore_index=True).sort_values(['symbol','day'])
    for field in ['open','high','low','close','volume','turnover']:
        panel[field] = pd.to_numeric(panel[field], errors='raise')
    if panel.duplicated(['symbol','day']).any() or not panel.day.isin(calendar).all():
        raise ValueError('Duplicate or off-calendar bar')
    panel = panel[(panel.volume > 0) & (panel.turnover > 0)].copy()
    if not ((panel.low > 0) & (panel.low <= panel[['open','close']].min(axis=1)) &
            (panel.high >= panel[['open','close']].max(axis=1))).all():
        raise ValueError('Invalid OHLC')
    if set(panel.symbol) != set(stocks).union(ETFS):
        raise ValueError('Missing symbol history')
    panel['st'] = [symbol[:6] in flags[day] for day, symbol in zip(panel.day, panel.symbol)]
    local = pd.read_parquet(external / 'adjust_factor.parquet')
    local.symbol = local.symbol + '.' + local.exchange
    local['day'] = local.date.dt.strftime('%Y%m%d')
    factors = [local.loc[(local.day <= '20260930') & ~local.symbol.isin(ETFS), ['symbol','day','adj_factor']]]
    latest = panel.groupby('symbol').day.max()
    for symbol in [*ETFS, *stocks]:
        kind = 'etf' if symbol in ETFS else 'stock'
        begin = '20170101' if kind == 'etf' else '20261001'
        if begin > end or latest[symbol] < begin:
            continue
        path = folder / f'adj-{symbol}.parquet'
        if not path.exists():
            daily = getattr(api, kind + '_adjust_factor')(symbol=symbol, start_date=begin, end_date=end,
                                                          page_size=500, all_pages=True)
            daily['day'] = daily.trade_date.astype(str)
            daily[['symbol','day','adj_factor']].to_parquet(path, index=False)
        factors.append(pd.read_parquet(path))
    factors = pd.concat(factors, ignore_index=True)
    panel = panel.merge(factors, how='left', on=['symbol','day'], validate='1:1')
    required = panel.symbol.isin(ETFS) | (panel.day > '20260930')
    if panel.loc[required, 'adj_factor'].isna().any():
        raise ValueError('Missing daily adjustment')
    factors = factors[factors.symbol.isin(panel.symbol.unique()) & factors.day.between(calendar[0], end)]
    factors = factors[factors.adj_factor.astype(float) != 1].copy()
    factors['adj_factor'] = factors.adj_factor.astype(float)
    splits = pd.read_parquet(external / 'dividends.parquet')
    splits['symbol'] = splits.symbol + '.' + splits.exchange
    splits['day'] = splits.ex_date.dt.strftime('%Y%m%d')
    last_external_day = splits.day.dropna().max()
    more = []
    for symbol in factors.loc[(factors.day > '20260930') & ~factors.symbol.isin(ETFS), 'symbol'].unique():
        path = folder / f'actions-{symbol}.parquet'
        if not path.exists():
            records = api.stock_dividends_effective(symbol=symbol)
            recent_dividend_rows(records, last_external_day).to_parquet(path, index=False)
        rows = pd.read_parquet(path)
        rows = rows[rows.day > last_external_day].copy()
        if not rows.empty:
            more.append(rows)
    splits = pd.concat([splits, *more], ignore_index=True)
    for field in ['cash_dividend_ratio','bonus_issue_ratio','bonus_issue_from_capital_reserves_ratio']:
        splits[field] = pd.to_numeric(splits[field]).fillna(0.)
    splits['split'] = splits.bonus_issue_ratio + splits.bonus_issue_from_capital_reserves_ratio
    dated = splits[splits.day.notna()].copy()
    duplicate = dated.groupby(['symbol', 'day']).size()
    if duplicate.gt(1).any():
        examples = [f'{symbol}/{day}' for symbol, day in duplicate[duplicate.gt(1)].head(5).index]
        raise ValueError('Unresolved dividend identity; duplicate symbol/day rows: ' + ', '.join(examples))
    splits = dated.set_index(['symbol', 'day'])[['split', 'cash_dividend_ratio']]
    actions = factors.merge(splits, how='left', on=['symbol','day']).fillna(0.)
    actions = pd.merge_asof(actions.assign(when=pd.to_datetime(actions.day)).sort_values('when').drop(columns='day'),
                            panel[['symbol','day']].assign(when=pd.to_datetime(panel.day)).sort_values('when'),
                            by='symbol', on='when', direction='forward')
    events = actions.groupby(['symbol','day']).agg(adj_factor=('adj_factor','prod'), split=('split','sum'),
                                                   dividend=('cash_dividend_ratio','sum'))
    panel = panel.drop(columns='adj_factor').merge(events, how='left', on=['symbol','day'])
    panel = panel.fillna({'adj_factor': 1., 'split': 0., 'dividend': 0.})
    etf = panel.symbol.isin(ETFS)
    previous = panel.groupby('symbol').close.shift(1)
    panel.loc[etf, 'dividend'] = (previous * (1 - 1 / panel.adj_factor)).fillna(0.)[etf].round(3)
    halted = pd.read_parquet(external / 'suspension.parquet')
    halted['symbol'] = halted.symbol + '.' + halted.exchange
    halted['day'] = halted.date.dt.strftime('%Y%m%d')
    suspended = halted.loc[halted.suspension_type.isin(['full-day','pre-market']), ['symbol','day']]
    panel['suspended'] = pd.MultiIndex.from_frame(panel[['symbol','day']]).isin(pd.MultiIndex.from_frame(suspended))
    if not (panel.adj_factor > 0).all():
        raise ValueError('Invalid adjustment factor')
    freeze_halts(api, folder, calendar)
    panel.to_parquet(path_daily, index=False)
    audit = dict(end=end, calendar=calendar, pools=pools, st_days=origins, stocks=len(stocks), rows=len(panel),
                 sha256=digest(path_daily), etfs=list(ETFS),
                 st={day: sorted(flags[day].intersection({symbol[:6] for symbol in stocks})) for day in calendar})
    manifest.write_text(json.dumps(audit, indent=2))
    print(path_daily, len(panel), audit['sha256'])


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--end', default='20261215')
    cli.add_argument('--halts-only', action='store_true')
    cli.add_argument('--external', type=Path, default=Path.home() / 'Desktop/strat-factorResearch/external/ftshare')
    cli.add_argument('--catalog', type=Path, default=Path.home() / 'Library/Application Support/FTShareV6/live-main/catalog/market.sqlite3')
    freeze(**vars(cli.parse_args()))
