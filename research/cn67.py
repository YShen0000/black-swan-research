"""CN67: reconcile CN40 fills and limit rejections against separately frozen bounds."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import limit_gaps, pool_clock
from .execution_coverage import SNAPSHOT, key_coverage
from .freeze import ROOT, digest
from .stock_universe import inactive_codes
from .limits import download_limits


GAPS = '3092c7d4089c020cbb435c45577e26f9f826f3b820ca4eed36c129571ed0f5c2'


def batches():
    path = ROOT/'limit_gaps.csv'
    if digest(path) != GAPS:
        raise ValueError('CN41 gap inventory changed')
    gaps = pd.read_csv(path, dtype={'day': str})
    pairs = list(zip(gaps.symbol, gaps.day.str[:4].astype(int)))
    rejects = {pair for pair, count in zip(pairs, gaps.limit_rejects) if count}
    yield ROOT/'cn41_rejects', rejects
    remaining = sorted(set(pairs) - rejects)
    for part in range(3):
        yield ROOT/f'cn67_fills_{part}', remaining[part::3]


def download():
    days = json.loads((ROOT/'cache'/SNAPSHOT/'cn01.json').read_bytes())['calendar']

    def fetch(batch):
        folder, pairs = batch
        folder.mkdir(exist_ok=True)
        if not (folder/'limits.parquet').exists():
            download_limits(folder, days, pairs)

    with ThreadPoolExecutor(max_workers=3) as workers:
        list(workers.map(fetch, batches()))


def reconcile(panel, orders, limits):
    keys = ['day', 'symbol']
    if limits.duplicated(keys).any() or limits[keys].isna().any().any():
        raise ValueError('Ambiguous stock limit key')
    prices = limits[['pre_close', 'down_limit', 'up_limit']]
    valid = (np.isfinite(prices).all(axis=1) & limits.down_limit.gt(0)
             & limits.down_limit.lt(limits.pre_close) & limits.pre_close.lt(limits.up_limit))
    selected = orders.loc[orders.qty.ne(0) | orders.status.eq('limit')]
    rows = selected.join(panel.open, on=keys, validate='many_to_one').merge(
        limits.assign(valid=valid), on=keys, how='left', validate='many_to_one', indicator=True)
    refused = rows.status.eq('limit')
    buy = rows.requested.gt(0)
    if (not rows.open.gt(0).all() or not rows.price.eq(rows.open).all() or rows.requested.eq(0).any()
            or not rows.qty.eq(0).equals(refused) or (rows.qty.mul(rows.requested) < 0).any()):
        raise ValueError('Invalid CN40 execution or mismatched opening quote')
    inside = rows.open.between(rows.down_limit, rows.up_limit)
    touched = rows.open.eq(rows.up_limit).where(buy, rows.open.eq(rows.down_limit))
    rows['check'] = np.select([rows['_merge'].eq('left_only'), ~rows.valid.eq(True),
                               ~inside, touched.ne(refused)],
                              ['missing', 'invalid', 'outside', 'wrong_side'], default='matched')
    rows['inactive_code'] = [symbol in inactive_codes(day) for symbol, day in zip(rows.symbol, rows.day)]
    summary = dict(panel=key_coverage(panel.index.to_frame(index=False), limits.loc[valid]),
                   invalid_limits=int((~valid).sum()), inactive_orders=int(rows.inactive_code.sum()),
                   inactive_days=int(rows.loc[rows.inactive_code, keys].drop_duplicates().shape[0]), accounts={})
    for capital, group in [('all', rows), *rows.groupby('capital')]:
        parts = {}
        for label, part in [('fills', group[group.qty.ne(0)]), ('rejects', group[group.status.eq('limit')])]:
            counts = part.check.value_counts().to_dict()
            exact = len(part) - counts.get('missing', 0) - counts.get('invalid', 0)
            parts[label] = dict(rows=len(part), days=len(part.drop_duplicates(keys)), exact=exact,
                                matched=counts.get('matched', 0), counts=counts)
        summary['accounts'][str(capital)] = parts
    return summary, rows.drop(columns=['valid', '_merge'])


def audit():
    panel, orders, base, sources = limit_gaps.inputs()
    manifest = ROOT/'cache'/SNAPSHOT/'cn01.json'
    sources['cn01.json'] = digest(manifest)
    calendar = set(json.loads(manifest.read_bytes())['calendar'])
    frames = [base]
    for folder, pairs in batches():
        path = folder/'limits.parquet'
        frame = pd.read_parquet(path)
        observed = set(zip(frame.symbol, frame.day.str[:4].astype(int)))
        if not observed.issubset(pairs) or not frame.day.isin(calendar).all():
            raise ValueError('Unexpected symbol or date in ' + folder.name)
        sources[str(path.relative_to(ROOT))] = digest(path)
        frames.append(frame)
    report, rows = reconcile(panel, orders, pd.concat(frames, ignore_index=True))
    bars = panel.reset_index()
    duplicate = bars.duplicated(['day', 'open', 'high', 'low', 'close', 'volume', 'turnover'], keep=False)
    report['duplicate_bars'] = bars.loc[duplicate].groupby('symbol').size().to_dict()
    report['sources'] = {**sources, 'limit_gaps.csv': GAPS}
    return report, rows


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--download', action='store_true', help='fetch missing FTShare batches before auditing')
    if parser.parse_args().download:
        download()
    print(pool_clock.archive('cn67', audit))
