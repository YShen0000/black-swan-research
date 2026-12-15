"""CN05: freeze only ETF rebalance minutes, then replay the locked signals offline."""
import argparse
import json

import numpy as np
import pandas as pd

from .freeze import ETFS, ROOT, digest
from .model import fee


def freeze(folder, sessions, symbols=ETFS):
    import ftshare
    path = folder / 'cn05.parquet'
    if path.exists():
        raise FileExistsError(path)
    archive = folder / 'minutes'
    archive.mkdir(exist_ok=True)
    api = ftshare.market_api(timeout=30)
    frames = []
    for day in sessions:
        cache = archive / f'{day}.parquet'
        if not cache.exists():
            start = int(pd.Timestamp(day+' 09:30', tz='Asia/Shanghai').timestamp()*1000)
            rows = api.etf_minutes_batch(symbols=list(symbols), interval_value=1, adjust_kind='none',
                                         since_ts_millis=start-60000, until_ts_millis=start+11*60000, limit=100)
            if len(rows) != len(symbols) or set(rows.symbol) != set(symbols):
                raise ValueError(f'Incomplete batch: {day}')
            pieces = []
            for batch in rows.itertuples():
                if len(batch.items) != int(batch.total):
                    raise ValueError(f'Truncated {day} {batch.symbol}')
                if not batch.items:
                    continue
                frame = pd.DataFrame(batch.items).apply(pd.to_numeric, errors='raise')
                offset = frame.ts_millis-start
                if (offset%60000).any() or not offset.between(-60000, 660000).all() or not (
                        frame.ts_millis-frame.ts_millis_open == 60000).all():
                    raise ValueError(f'Unexpected timestamps: {day} {batch.symbol}')
                pieces.append(frame.assign(day=day, symbol=batch.symbol, minute=offset//60000))
            if not pieces:
                raise ValueError(f'No minutes: {day}')
            pd.concat(pieces, ignore_index=True).to_parquet(cache, index=False)
        frame = pd.read_parquet(cache)
        if set(frame.day) != {day} or not set(frame.symbol) <= set(symbols) or frame.duplicated(['symbol','minute']).any():
            raise ValueError(f'Invalid cached minutes: {day}')
        frames.append(frame[frame.minute.between(1, 10)])
    tape = pd.concat(frames, ignore_index=True).sort_values(['day','symbol','minute'])
    tape.to_parquet(path, index=False)
    print(len(tape), '/', len(sessions)*len(symbols)*10, digest(path))


def windows(path, sessions, bars, symbols=ETFS):
    tape = pd.read_parquet(path)
    if (not set(tape.day) <= set(sessions) or not set(tape.symbol) <= set(symbols)
            or tape.duplicated(['day','symbol','minute']).any() or not tape.minute.between(1, 10).all()):
        raise ValueError('Unexpected ETF minute keys')
    timestamps = pd.to_datetime(tape.ts_millis, unit='ms', utc=True).dt.tz_convert('Asia/Shanghai')
    if not (timestamps.dt.strftime('%Y%m%d%H%M%S') == tape.day+'09'+(30+tape.minute).astype(str)+'00').all():
        raise ValueError('Unexpected minute labels')
    values = tape[['low','high','open','close','volume','turnover']]
    vwap = tape.turnover / tape.volume.where(tape.volume > 0)
    bad_price = (tape.volume > 0) & ~vwap.between(tape.low-.0005, tape.high+.0005)
    tape['invalid'] = (bad_price | ~np.isfinite(values).all(axis=1) | (tape.low <= 0)
                       | ~tape.open.between(tape.low, tape.high) | ~tape.close.between(tape.low, tape.high)
                       | (tape.volume < 0) | (tape.turnover < 0) | ((tape.volume == 0) & (tape.turnover != 0)))
    result = {}
    audit = dict(rows=len(tape), price_conflicts=int(bad_price.sum()), empty=0, invalid=0)
    for (day, symbol, selling), group in tape.groupby(['day','symbol',tape.minute <= 5]):
        bar = bars[day].get(symbol)
        volume = int(group.volume.sum())
        low, high = group.low.min(), group.high.max()
        if len(group) == 5 and not volume:
            audit['empty'] += 1
            continue
        if len(group) != 5 or not bar or group.invalid.any() or low < bar.low-.0005 or high > bar.high+.0005:
            audit['invalid'] += 1
            continue
        price = group.turnover.sum()/volume
        if not low-1e-9 <= price <= high+1e-9:
            audit['invalid'] += 1
            continue
        result[day, symbol, selling] = (low, high, price, volume)
    reference = tape[(tape.minute == 5) & ~tape.invalid].set_index(['day','symbol']).close.to_dict()
    audit.update(valid=len(result), expected=len(sessions)*len(symbols)*2, sha256=digest(path))
    return result, reference, audit


def match(day, symbol, requested, lower, upper, budget, quotes, reference, participation):
    selling = requested < 0
    window = quotes.get((day, symbol, selling))
    reserved = 0.
    quantity = abs(requested)
    if not selling:
        mark = reference.get((day, symbol))
        if not mark or not lower <= mark <= upper:
            return 0, 0., 'no_reference', 0.
        ceiling = min(upper, np.floor(mark*1010+1e-8)/1000)
        quantity = min(quantity, int(budget/ceiling/100)*100)
        while quantity:
            reserved = quantity*ceiling + fee(day, symbol, quantity*ceiling, False, 1)
            if reserved <= budget:
                break
            quantity -= 100
        if not quantity:
            return 0, 0., 'cash', 0.
    if window is None:
        return 0, 0., 'no_window', reserved
    low, high, price, volume = window
    if low < lower or high > upper or (low <= lower if selling else high >= upper):
        return 0, 0., 'limit', reserved
    if not selling and high > ceiling:
        return 0, 0., 'guard', reserved
    status = 'partial' if quantity < abs(requested) else 'filled'
    if participation is not None:
        capacity = volume*participation//100//100*100
        if capacity < quantity:
            quantity, status = capacity, 'capacity'
    return -quantity if selling else quantity, price, status, reserved


def main(end):
    folder = ROOT / 'cache' / end
    audit = json.loads((ROOT / 'audit.json').read_text())
    if audit['end'] != end or audit['protocol'] != 'CN04' or not audit['limits_sha256']:
        raise ValueError('Run CN04 with limits first')
    for path, key in [(folder/'cn01.json', 'manifest'), (folder/'limits.parquet','limits'),
                      (ROOT/'summary.csv','summary'), (ROOT/'targets.csv','targets')]:
        if digest(path) != audit[key+'_sha256']:
            raise ValueError(f'Snapshot mismatch: {key}')
    calendar = json.loads((folder/'cn01.json').read_text())['calendar']
    sessions = [day for prev, day in zip(calendar, calendar[1:]) if day >= '20180101' and prev[:6] != day[:6]]
    freeze(folder, sessions)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--end', default='20261215')
    parser.add_argument('--download', action='store_true', required=True)
    main(parser.parse_args().end)
