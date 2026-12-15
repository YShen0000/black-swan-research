"""CN26: offline input and timing audit for RV60.v1."""
import json
import math
from pathlib import Path
import sys

if __name__ == '__main__' and not __package__:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd

from research import coverage, lab
from research.freeze import ROOT, digest
from research.forward import checksum


FACTOR = 'RV60.v1'
REASONS = {'st': '风险警示', 'suspended': '全天或盘前停牌', 'missing': '缺行情行',
           'bad_close': '收盘价非正或非有限', 'bad_adj': '复权增量非正或非有限', 'ok': '合格'}


def load_inputs():
    folder = ROOT/'cache'/lab.validation.DEVELOPMENT_END
    external = ROOT.parents[2]/'strat-factorResearch'/'external'/'ftshare'
    sources = {'CN14.lock.json': lab.forward.fingerprint()}
    for name in ('cn01.json', 'cn01.parquet', 'recent_halts.json', 'suspension.parquet'):
        history = name == 'suspension.parquet'
        sources[name] = digest((external if history else folder)/name)
        if sources[name] != (coverage.EXTERNAL if history else lab.SNAPSHOT)[name]:
            raise ValueError(f'Input changed: {name}')
    meta = json.loads((folder/'cn01.json').read_text())
    lab.validation.check_snapshot(meta, lab.validation.DEVELOPMENT_END)
    calendar = meta['calendar']
    symbols = sorted({symbol for pool in meta['pools'].values() for symbol in pool['stocks']})
    bars = pd.read_parquet(folder/'cn01.parquet', columns=['day','symbol','close','adj_factor','st','suspended'])
    bars = bars.set_index(['day','symbol'])
    if not bars.index.is_unique:
        raise ValueError('Duplicate stock-day quotes')
    grid = pd.MultiIndex.from_product([calendar, symbols], names=['day','symbol'])
    present = grid.isin(bars.index)
    bars = bars.reindex(grid)
    warnings = {(day, code) for day, codes in meta['st'].items() for code in codes}
    risk = pd.MultiIndex.from_product([calendar, [symbol[:6] for symbol in symbols]]).isin(warnings)
    if bars.loc[present, ['st','suspended']].isna().any().any() or not bars.st[present].eq(risk[present]).all():
        raise ValueError('Unknown or inconsistent stock status')
    halts = coverage.events(external, 'suspension.parquet')
    recent = json.loads((folder/'recent_halts.json').read_text())
    if sorted(recent) != [day for day in calendar if day > halts.date.max().strftime('%Y%m%d')]:
        raise ValueError('Incomplete recent halt snapshot')
    halts = halts[halts.suspension_type.isin(['full-day', 'pre-market'])]
    known = set(zip(halts.date.dt.strftime('%Y%m%d'), halts.symbol))
    known.update((day, symbol) for day, codes in recent.items() for symbol in codes)
    suspended = grid.isin(known) | bars.suspended.eq(True).to_numpy()
    fields = dict(close=bars.close.to_numpy(), adj=bars.adj_factor.to_numpy(), present=present,
                  st=risk, suspended=suspended)
    matrices = {key: values.reshape(len(calendar), len(symbols)) for key, values in fields.items()}
    return meta, symbols, matrices, sources


def schedule(meta, symbols):
    calendar = meta['calendar']
    columns = {symbol: pos for pos, symbol in enumerate(symbols)}
    rows = []
    for end, (signal, execution) in enumerate(zip(calendar, calendar[1:])):
        if signal[:6] == execution[:6] or signal < '20171229':
            continue
        pool = meta['pools'][execution[:4]]
        if end < 60 or pool['asof'] > signal or execution <= signal:
            raise ValueError(f'Invalid information cutoff: {signal}')
        for symbol in pool['stocks']:
            rows.append((signal, execution, int(execution[:4]), pool['asof'], symbol, end, columns[symbol]))
    plan = pd.DataFrame(rows, columns=['signal','execution','year','pool_asof','symbol','end','column'])
    months = pd.period_range('2017-12', '2026-11', freq='M').strftime('%Y%m').tolist()
    if (plan.signal.drop_duplicates().str[:6].tolist() != months or len(plan) != 8640
            or plan.duplicated(['signal','symbol']).any() or not plan.groupby('year').size().eq(960).all()):
        raise ValueError('Invalid monthly cohort')
    return plan


def calculate(inputs):
    close, adj = inputs['close'], inputs['adj']
    reason = np.select([inputs['st'].any(axis=1), inputs['suspended'].any(axis=1),
                        ~inputs['present'].all(axis=1), (~np.isfinite(close) | (close <= 0)).any(axis=1),
                        (~np.isfinite(adj) | (adj <= 0)).any(axis=1)], list(REASONS)[:-1], default='ok')
    valid = reason == 'ok'
    values = np.full(len(close), np.nan)
    returns = close[valid, 1:] * adj[valid, 1:] / close[valid, :-1] - 1
    values[valid] = returns.std(axis=1, ddof=1)
    if not np.isfinite(values[valid]).all():
        raise ValueError('Non-finite RV60')
    return values, reason


def build(plan, calendar, matrices):
    dates = np.asarray(calendar)
    indices = plan.end.to_numpy()[:, None] + np.arange(-60, 1)
    columns = plan.column.to_numpy()[:, None]
    inputs = {key: matrix[indices, columns] for key, matrix in matrices.items()}
    detail = plan.drop(columns=['end','column']).copy()
    detail['factor'] = FACTOR
    detail['window_start'] = dates[indices[:, 0]]
    latest = np.where(inputs['present'], indices, -1).max(axis=1)
    detail['last_input'] = np.where(latest >= 0, dates[latest], '')
    increments = inputs['adj'][:, 1:]
    detail['adj_events'] = (np.isfinite(increments) & (increments > 0) & (increments != 1)).sum(axis=1)
    detail['value'], detail['reason'] = calculate(inputs)
    if (detail.last_input > detail.signal).any() or ((detail.reason == 'ok') & (detail.last_input != detail.signal)).any():
        raise ValueError('Unexpected input timestamp')
    return detail


def verify_cutoffs(plan, calendar, matrices, detail):
    evidence = []
    for cutoff in ('20191231','20210630','20241231'):
        stop = calendar.index(cutoff) + 1
        prefix = plan[plan.signal <= cutoff]
        expected = detail.loc[prefix.index]
        truncated = {key: matrix[:stop] for key, matrix in matrices.items()}
        pd.testing.assert_frame_equal(expected, build(prefix, calendar[:stop], truncated), check_exact=True)
        changed = dict(matrices)
        for key, scale in [('close', 1.7), ('adj', .6)]:
            changed[key] = matrices[key].copy()
            changed[key][stop:] *= scale
        perturbed = build(plan, calendar, changed)
        pd.testing.assert_frame_equal(expected, perturbed.loc[prefix.index], check_exact=True)
        affected = int((perturbed.value.notna() & perturbed.value.ne(detail.value)).sum())
        if not affected:
            raise ValueError('Future perturbation was ineffective')
        evidence.append(dict(cutoff=cutoff, rows=len(prefix), truncated_equal=True,
                             perturbed_equal=True, changed_after=affected))
    return evidence


def verify_scalar(plan, matrices, detail):
    worst = 0.
    checked = 0
    for row in plan.itertuples():
        window = slice(row.end-60, row.end+1)
        close = matrices['close'][window, row.column].tolist()
        adj = matrices['adj'][window, row.column].tolist()
        if matrices['st'][window, row.column].any():
            reason = 'st'
        elif matrices['suspended'][window, row.column].any():
            reason = 'suspended'
        elif not matrices['present'][window, row.column].all():
            reason = 'missing'
        elif not all(math.isfinite(price) and price > 0 for price in close):
            reason = 'bad_close'
        elif not all(math.isfinite(factor) and factor > 0 for factor in adj):
            reason = 'bad_adj'
        else:
            reason = 'ok'
        if reason != detail.at[row.Index, 'reason']:
            raise ValueError(f'Rejection mismatch: {row.signal} {row.symbol}')
        if reason == 'ok':
            changes = [close[pos]*adj[pos]/close[pos-1]-1 for pos in range(1, 61)]
            mean = math.fsum(changes)/60
            scalar = math.sqrt(math.fsum((change-mean)**2 for change in changes)/59)
            error = abs(scalar - detail.at[row.Index, 'value'])
            if not math.isfinite(error) or error > 1e-14:
                raise ValueError(f'RV60 mismatch: {row.signal} {row.symbol}')
            checked += 1
            worst = max(worst, error)
    return dict(rows=len(plan), values=checked, max_abs_error=worst, tolerance=1e-14)


def verify_rejections():
    cases = [('present', False, 'missing'), ('st', True, 'st'), ('suspended', True, 'suspended'),
             ('close', 0., 'bad_close'), ('close', np.inf, 'bad_close'), ('adj', -1., 'bad_adj'),
             ('adj', np.nan, 'bad_adj')]
    shape = (len(cases), 61)
    inputs = dict(close=np.ones(shape), adj=np.ones(shape), present=np.ones(shape, bool),
                  st=np.zeros(shape, bool), suspended=np.zeros(shape, bool))
    for index, (key, invalid, _) in enumerate(cases):
        inputs[key][index, 30] = invalid
    values, reasons = calculate(inputs)
    if not np.isnan(values).all() or reasons.tolist() != [case[2] for case in cases]:
        raise ValueError('Invalid rejection behavior')
    return [f'{key}={invalid}: {reason}' for key, invalid, reason in cases]


def audit():
    meta, symbols, matrices, sources = load_inputs()
    plan = schedule(meta, symbols)
    detail = build(plan, meta['calendar'], matrices)
    cutoffs = verify_cutoffs(plan, meta['calendar'], matrices, detail)
    scalar = verify_scalar(plan, matrices, detail)
    cases = verify_rejections()
    source_id = checksum(sources)
    detail['source_sha256'] = source_id
    years = []
    for year, group in detail.groupby('year'):
        counts = group.reason.value_counts().reindex(REASONS, fill_value=0).to_dict()
        eligible = counts.pop('ok')
        years.append(dict(year=int(year), eligible=eligible, total=len(group), coverage=eligible/len(group), **counts))
    total = len(detail)
    eligible = scalar['values']
    summary = dict(factor=FACTOR, signals=int(detail.signal.nunique()), total=total, eligible=eligible, coverage=eligible/total,
                   summary=f'RV60.v1 在 108 个信号日合格 {eligible:,}/{total:,}（{eligible/total:.2%}），时点和数值校验通过，不代表可交易。',
                   years=years, reasons={key: sum(row[key] for row in years) for key in REASONS if key != 'ok'},
                   labels=REASONS, sources=sources, source_sha256=source_id, cutoffs=cutoffs, scalar=scalar,
                   rejection_cases=cases, checks=['冻结指纹与年度池', '历史截断', '未来行情扰动', '标量复算', '异常拒绝'],
                   fields=dict(signal='收盘信号日', execution='最早执行日', year='执行年', pool_asof='年度池冻结日',
                               symbol='沪深证券代码', factor='因子版本', window_start='61 日窗口起点',
                               last_input='窗口内最后有行情行的日期，无行留空', adj_events='60 个收益日内有效非一增量数',
                               value='未年化样本标准差，小数；拒绝留空', reason='互斥主因', source_sha256='输入组合指纹'),
                   definition='std(close[t]*adj_factor[t]/close[t-1]-1, 60 sessions, ddof=1), unannualized',
                   timing='信号日收盘后可用，最早下一交易日；同源快照不证明严格实时 PIT。')
    return summary, detail


if __name__ == '__main__':
    report, rows = audit()
    csv_path = ROOT/'rv60.csv'
    rows.to_csv(csv_path, index=False)
    report['csv_sha256'] = digest(csv_path)
    (ROOT/'rv60.json').write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)+'\n', encoding='utf-8')
    print(report['summary'])
