"""CN14 prospective ETF signals. No orders, private holdings or historical imports."""
import argparse
import hashlib
import json
import os
from datetime import datetime
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from .freeze import ETFS, ROOT, digest
from .model import rotation
from .paper import market_inputs, prices

LOCK = Path(__file__).with_name('CN14.lock.json')
MONTHS = tuple(pd.period_range('2026-12', periods=12, freq='M').strftime('%Y%m'))
POLICIES = ('V', 'L', 'R', 'H')
FIELDS = ('open', 'close', 'volume', 'adj_factor')
ZONE = ZoneInfo('Asia/Shanghai')


def now():
    return datetime.now(ZONE)


def fingerprint():
    locked = json.loads(LOCK.read_text())
    actual = {name: digest(LOCK.with_name(name)) for name in
              ('forward.py', 'paper.py', 'model.py', 'freeze.py', 'styles.py')}
    if locked != actual:
        raise ValueError('CN14 source lock mismatch; restore the pinned version before recording')
    return digest(LOCK)


def checksum(record):
    payload = json.dumps(record, sort_keys=True, allow_nan=False, separators=(',', ':'))
    return hashlib.sha256(payload.encode()).hexdigest()


def check_window(stamp, signal):
    if (stamp.utcoffset() != stamp.astimezone(ZONE).utcoffset() or stamp.strftime('%Y%m%d') != signal
            or stamp.hour < 16 or signal <= '20261215' or signal[:6] not in MONTHS):
        raise ValueError('Outside CN14 recording window: month-end only, 16:00–23:59 Shanghai, no backfill')


def allocations(data, days):
    sessions = list(data.index.unique(level='day'))
    if (len(sessions) != 200 or len(days) != 3 or sessions[-1] != days[0] or days[0][:6] == days[1][:6]
            or sessions + days[1:] != sorted(set(sessions + days[1:]))
            or not data.index.equals(pd.MultiIndex.from_product([sessions, sorted(ETFS)]))
            or tuple(data.columns) != FIELDS):
        raise ValueError('CN14 data cutoff or execution calendar mismatch')
    for day in sessions + days[1:]:
        if datetime.strptime(day, '%Y%m%d').strftime('%Y%m%d') != day:
            raise ValueError('Invalid date')
    _, adjusted = prices(data)
    targets = rotation(adjusted, days[0])
    for key in POLICIES:
        weights = targets[key]
        if (not set(weights).issubset(ETFS) or sum(weights.values()) > 1 + 1e-12 or
                any(not 0 < weight <= 1 for weight in weights.values())):
            raise ValueError(f'Invalid {key} target')
    return {key: targets[key] for key in POLICIES}


def read_journal():
    version = fingerprint()
    entries = {}
    previous = None
    for path in sorted((ROOT/'forward').glob('*.json')):
        entry = json.loads(path.read_text())
        receipt = entry.pop('sha256')
        if (checksum(entry) != receipt or entry['previous'] != previous or entry['version'] != version
                or entry['protocol'] != 'CN14' or entry['symbols'] != sorted(ETFS) or entry['fields'] != list(FIELDS)):
            raise ValueError(f'Broken CN14 receipt or source chain: {path.name}')
        days = entry['days']
        start, sealed = (datetime.fromisoformat(entry[field]) for field in ('started', 'sealed'))
        for stamp in (start, sealed):
            check_window(stamp, days[0])
        if path.stem != days[0][:6] or not start <= sealed <= now():
            raise ValueError(f'Invalid CN14 recording time: {path.name}')
        index = pd.MultiIndex.from_product([entry['sessions'], sorted(ETFS)], names=['day','symbol'])
        data = pd.DataFrame(entry['bars'], index=index, columns=FIELDS, dtype=float)
        if allocations(data, days) != entry['targets']:
            raise ValueError(f'CN14 target cannot be reproduced: {path.name}')
        entries[path.stem] = dict(entry, sha256=receipt)
        previous = receipt
    return entries


def seal():
    started = now()
    signal = started.strftime('%Y%m%d')
    check_window(started, signal)
    version = fingerprint()
    entries = read_journal()
    month = signal[:6]
    if entries and month <= max(entries):
        raise FileExistsError('CN14 month already recorded; cannot replace or backfill')
    data, days = market_inputs(signal, month_end_only=True)
    if days[0] != signal:
        raise ValueError('FTShare did not confirm today as month-end')
    targets = allocations(data, days)
    record = dict(protocol='CN14', version=version, previous=entries[max(entries)]['sha256'] if entries else None,
                  started=started.isoformat(), days=days, sessions=list(data.index.unique(level='day')),
                  symbols=sorted(ETFS), fields=FIELDS, bars=data.to_numpy().tolist(), targets=targets,
                  numpy=np.__version__, pandas=pd.__version__)
    folder = ROOT/'forward'
    folder.mkdir(parents=True, exist_ok=True)
    sealed = now()
    check_window(sealed, signal)
    if sealed < started or version != fingerprint():
        raise ValueError('Clock or code changed during recording')
    record['sealed'] = sealed.isoformat()
    record['sha256'] = checksum(record)
    with NamedTemporaryFile(mode='w', dir=folder) as temporary:
        json.dump(record, temporary, sort_keys=True, allow_nan=False)
        temporary.flush()
        os.fsync(temporary.fileno())
        check_window(now(), signal)
        os.link(temporary.name, folder/f'{month}.json')
    print(f"CN14 {signal} · {record['sha256']}")


def status():
    entries = read_journal()
    stamp = now()
    current = stamp.strftime('%Y%m')
    missing = [month for month in MONTHS if month < current and month not in entries]
    rows = []
    for month in MONTHS:
        entry = entries.get(month)
        if not entry:
            state = '缺失 · 不可补录' if month in missing else '尚未留档' if month == current else '未到期'
            rows.append(f'<tr><th>{month}</th><td colspan="5">{state}</td></tr>')
            continue
        cells = []
        for key in POLICIES:
            weights = entry['targets'][key]
            parts = [f'{symbol} {weight:.2%}' for symbol, weight in weights.items()]
            parts.append(f'现金 {max(0., 1-sum(weights.values())):.2%}')
            cells.append('<td>' + '<br>'.join(parts) + '</td>')
        rows.append(f'<tr><th>{entry["days"][0]}</th><td>{escape(entry["sealed"][11:19])}<br>'
                    f'<code>{entry["sha256"][:12]}</code></td>{"".join(cells)}</tr>')
    summary = f'CN14 · 已核验 {len(entries)}/12 个月末 · 缺失 {len(missing)} 个月'
    ROOT.mkdir(parents=True, exist_ok=True)
    (ROOT/'forward.html').write_text(f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>前瞻信号档案 · CN14</title>
<style>body{{margin:4% auto;padding:0 4%;max-width:1100px;background:#f3f6f6;color:#162d3a;font:16px/1.65 system-ui}}
section{{overflow:auto;background:white;border-radius:12px}}table{{border-collapse:collapse;width:100%;text-align:left;white-space:nowrap}}
th,td{{padding:12px;border-bottom:1px solid #dde5e5}}thead{{background:#162d3a;color:white}}a,b{{color:#086c62}}</style>
<a href="index.html">← 历史工作台</a><h1>前瞻信号档案</h1><b>{summary}</b>
<p>核验时间：{stamp:%Y-%m-%d %H:%M:%S} 上海时间 · 本机记录，非第三方授时。仅为目标权重，不是成交、持仓或收益。</p>
<section><table><thead><tr><th>月份 / 信号日</th><th>封存时间 / 摘要</th><th>V · 主观察</th><th>L · 六成</th>
<th>R · 原仓位</th><th>H · 分散</th></tr></thead><tbody>{''.join(rows)}</tbody></table></section>
<p>仅在月末最后交易日 16:00 后运行 <code>python3 -m research.forward seal</code>，将读取 FTShare 行情。
离线重新核验：<code>python3 -m research.forward status</code>。漏月不补，首期不用于自动上线。</p></html>''')
    print(summary, ROOT/'forward.html')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('seal', 'status'))
    if parser.parse_args().action == 'seal':
        seal()
    status()
