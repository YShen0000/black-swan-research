"""Freeze FTShare daily limits only for instrument-years needed by the replay."""
import argparse
import json

import pandas as pd

from .freeze import ETFS, FUNDS, ROOT, STOCK, digest


def freeze_limits(end, supplement=False, sized=False):
    folder = ROOT / 'cache' / end
    days = json.loads((folder / 'cn01.json').read_text())['calendar']
    audit = json.loads((ROOT / 'audit.json').read_text())
    if days[-1] != end or audit['end'] != end:
        raise ValueError('Run the offline replay for the same end date first')
    path = ROOT / ('sized_targets.csv' if sized else 'targets.csv')
    if digest(path) != (audit['sized']['targets_sha256'] if sized else audit['targets_sha256']):
        raise ValueError('Target file does not match replay')
    targets = pd.read_csv(path, dtype={'signal': str})
    sessions = dict(zip(days, days[1:]))
    pairs = set() if sized else {(symbol, year) for year in range(2018, int(end[:4])+1) for symbol in ETFS}
    for row in targets.itertuples():
        if STOCK.fullmatch(row.symbol):
            year = int(sessions[row.signal][:4])
            pairs.add((row.symbol, year))
            if sessions[row.signal][4:6] == '12' and year < int(end[:4]):
                pairs.add((row.symbol, year+1))
    if supplement or sized:
        sources = [folder / 'limits.parquet']
        if sized and (folder/'cn09'/'limits.parquet').exists():
            sources.append(folder/'cn09'/'limits.parquet')
        for source in sources:
            old = pd.read_parquet(source)
            pairs.difference_update(zip(old.symbol, old.day.str[:4].astype(int)))
        folder = folder / ('cn10' if sized else 'cn09')
        folder.mkdir(exist_ok=True)
    if pairs:
        download_limits(folder, days, pairs)


def download_limits(folder, days, pairs):
    import ftshare
    end = days[-1]
    archive = folder / 'limits.parquet'
    if archive.exists():
        raise FileExistsError(archive)
    cache = folder / 'limits'
    cache.mkdir(exist_ok=True)
    api = ftshare.market_api(timeout=30)
    frames = []
    columns = ['symbol', 'trade_date', 'pre_close', 'down_limit', 'up_limit']
    for index, (symbol, year) in enumerate(sorted(pairs, key=lambda pair: (pair[0] not in FUNDS, pair))):
        path = cache / f'{symbol}-{year}.parquet'
        if not path.exists():
            kind = 'etf' if symbol in FUNDS else 'stock'
            frame = api.stk_limit(instrument_type=kind, symbol=symbol, start_date=f'{year}0101',
                                  end_date=min(end, f'{year}1231'), page_size=500, all_pages=True)
            if frame.empty:
                frame = pd.DataFrame(columns=columns)
            elif not (frame.symbol.eq(symbol) & frame.instrument_type.eq(kind)).all():
                raise ValueError(f'Unexpected limit instrument: {symbol} {year}')
            frame = frame[columns].copy()
            frame['trade_date'] = frame.trade_date.astype(str)
            if not frame.trade_date.str.startswith(str(year)).all() or frame.trade_date.duplicated().any():
                raise ValueError(f'Unexpected limit dates: {symbol} {year}')
            for field in columns[2:]:
                frame[field] = pd.to_numeric(frame[field], errors='raise')
            frame.to_parquet(path, index=False)
        frames.append(pd.read_parquet(path))
        if index % 25 == 0:
            print(index+1, '/', len(pairs), 'instrument-years', flush=True)
    limits = pd.concat(frames, ignore_index=True).rename(columns={'trade_date': 'day'})
    if limits.empty or not limits.day.isin(days).all() or limits.duplicated(['symbol','day']).any():
        raise ValueError('Empty, off-calendar or duplicate price limits')
    limits.to_parquet(archive, index=False)
    print('Limit rows:', len(limits), 'sha256:', digest(archive))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--end', default='20261215')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--supplement', action='store_true')
    mode.add_argument('--sized', action='store_true')
    args = parser.parse_args()
    freeze_limits(args.end, args.supplement, args.sized)
