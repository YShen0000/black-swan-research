"""CN27: evaluate frozen risk buckets, never a trading or return forecast."""
import json

import numpy as np
import pandas as pd

from . import lab, rv60
from .freeze import ROOT, digest


def assignments(plan, calendar, matrices, benchmark, pools):
    rows = rv60.build(plan, calendar, matrices)
    market = benchmark.reindex(calendar)
    if (market.suspended.any() or not np.isfinite(market[['close','adj_factor']]).all().all()
            or (market[['close','adj_factor']] <= 0).any().any()):
        raise ValueError('Invalid 510300 history')
    adjusted = market.close * market.adj_factor.cumprod()
    average = adjusted.rolling(200).mean()
    if rows.signal.map(average).isna().any():
        raise ValueError('Missing market state')
    rows['state'] = rows.signal.map((adjusted > average).map({True: 'above', False: 'other'}))
    previous = {int(year)+1: set(pool['stocks']) for year, pool in pools.items()}
    rows['membership'] = ['initial' if year not in previous else 'retained' if symbol in previous[year] else 'new'
                          for year, symbol in zip(rows.year, rows.symbol)]
    grouped = rows.sort_values(['signal','symbol']).groupby('signal').value
    ordinal = grouped.rank(method='first')-1
    rows['bucket'] = (1+5*ordinal//grouped.transform('count')).astype('Int64')
    return rows


def outcomes(plan, calendar, matrices):
    ends = {day[:6]: index for index, (day, following) in enumerate(zip(calendar, calendar[1:]))
            if day[:6] != following[:6]}
    blocks = []
    for execution, group in plan.groupby('execution'):
        stop = ends.get(execution[:6])
        start = int(group.end.iloc[0])+1
        if calendar[start] != execution or (group.end != start-1).any():
            raise ValueError('Signal and first observation out of order')
        if stop is None:
            blocks.append(pd.DataFrame({'label': 'pending'}, index=group.index))
            continue
        if stop-start < 2:
            raise ValueError('Incomplete trading month')
        fields = {key: matrix[start:stop+1, group.column.to_numpy()].T for key, matrix in matrices.items()}
        warned = fields['st'].any(axis=1)
        fields['st'] = np.zeros_like(fields['st'])
        vol, reason = rv60.calculate(fields)
        valid = reason == 'ok'
        drawdown = np.full(len(group), np.nan)
        close, adj = fields['close'][valid], fields['adj'][valid]
        path = close * adj.cumprod(axis=1)
        drawdown[valid] = (1-path/np.maximum.accumulate(path, axis=1)).max(axis=1)
        blocks.append(pd.DataFrame(dict(label=reason, through=calendar[stop], observations=stop-start,
                                        future_st=warned, volatility=vol, drawdown=drawdown), index=group.index))
    return pd.concat(blocks).sort_index()


def coverage(rows):
    rejected = rows[rows.reason != 'ok']
    counts = rejected.symbol.value_counts()
    peak = rejected.groupby('execution').size()
    groups = {}
    for key in ('state', 'membership'):
        for label, frame in rows.groupby(key):
            groups[label] = dict(total=len(frame), rejected=int(frame.value.isna().sum()))
    return dict(rejected=len(rejected), symbols=len(counts), top10=int(counts.head(10).sum()),
                causes=rejected.reason.value_counts().to_dict(), peak=int(peak.max()),
                months=peak[peak == peak.max()].index.tolist(), groups=groups)


def monthly(rows):
    result = []
    for day, group in rows[rows.label != 'pending'].groupby('execution'):
        pairs = group[group.value.notna() & group.label.eq('ok')]
        rank = pairs[['value','volatility']].rank()
        corr = rank.value.corr(rank.volatility)
        buckets = pairs.groupby('bucket')[['volatility','drawdown']].mean().reindex(range(1, 6))
        result.append(dict(day=day, year=int(day[:4]), state=group.state.iloc[0], n=len(pairs),
                           smallest=int(pairs.bucket.value_counts().reindex(range(1, 6), fill_value=0).min()),
                           corr=corr, **{f'{name}{number}': value for name in buckets
                                         for number, value in buckets[name].items()}))
    return pd.DataFrame(result)


def summarize(panel):
    vol = panel[[f'volatility{number}' for number in range(1,6)]].mean().tolist()
    drawdown = panel[[f'drawdown{number}' for number in range(1,6)]].mean().tolist()
    return dict(months=len(panel), corr=float(panel['corr'].mean()), positive=int((panel['corr'] > 0).sum()),
                vol=vol, drawdown=drawdown, less_loss=int((panel.drawdown1 < panel.drawdown5).sum()))


def evaluate(rows):
    panel = monthly(rows)
    mature = rows[rows.bucket.notna() & rows.label.ne('pending')]
    missing = [dict(bucket=int(key), total=len(group), lost=int(group.label.ne('ok').sum()))
               for key, group in mature.groupby('bucket')]
    result = dict(coverage=coverage(rows), missing=missing, labels=mature.label.value_counts().to_dict(),
                  pending=int(rows.label.eq('pending').sum()), warned=int(mature.future_st.eq(True).sum()),
                  min_pairs=int(panel.n.min()), min_bucket=int(panel.smallest.min()))
    if (len(panel) != 107 or panel.n.min() < 40 or panel.smallest.min() < 5 or panel.isna().any().any()
            or len(missing) != 5 or any(item['lost'] > .05*item['total'] for item in missing)):
        return dict(**result, limited=True)
    sections = dict(full=panel, early=panel[panel.year < 2022], late=panel[panel.year >= 2022],
                    **{f'without{year}': panel[panel.year != year] for year in panel.year.unique()})
    primary = {name: summarize(group) for name, group in sections.items()}
    risk_failures = [name for name, row in primary.items() if row['corr'] < .20 or row['positive']*3 < row['months']*2]
    if not (np.diff(primary['full']['vol']) > 0).all():
        risk_failures.append('monotonicity')
    downside_failures = [name for name, row in primary.items() if row['drawdown'][0] >= row['drawdown'][-1]]
    if primary['full']['less_loss']*3 < len(panel)*2:
        downside_failures.append('frequency')
    extra = {str(key): summarize(group) for field in ('state','year') for key, group in panel.groupby(field)}
    return dict(**result, limited=False, sections=primary | extra, risk_failures=risk_failures,
                downside_failures=downside_failures, months=panel.to_dict('records'))


def verify(plan, meta, matrices, benchmark, rows):
    calendar = meta['calendar']
    evidence = []
    for cutoff in ('20191231', '20210630', '20241231'):
        stop = calendar.index(cutoff)+1
        prefix = plan[plan.signal <= cutoff]
        truncated = {key: array[:stop] for key, array in matrices.items()}
        past = assignments(prefix, calendar[:stop], truncated, benchmark, meta['pools'])
        pd.testing.assert_frame_equal(past, rows.loc[past.index, past.columns], check_exact=True)
        changed = {key: array.copy() for key, array in matrices.items()}
        changed['present'][stop:] = False
        changed['close'][stop:] *= 2
        shock = benchmark.copy()
        shock.loc[shock.index > cutoff, 'close'] *= 3
        affected = assignments(prefix, calendar, changed, shock, meta['pools'])
        pd.testing.assert_frame_equal(past, affected, check_exact=True)
        known = prefix[prefix.execution.str[:6] < cutoff[:6]]
        labels = outcomes(known, calendar[:stop], truncated)
        pd.testing.assert_frame_equal(labels, rows.loc[labels.index, labels.columns], check_dtype=False, check_exact=True)
        last = prefix[prefix.signal == cutoff]
        if not outcomes(last, calendar, changed).label.eq('missing').all():
            raise ValueError('Future data deletion did not remove labels')
        evidence.append(dict(cutoff=cutoff, signals=len(prefix), labels=len(known)))
    return evidence


def audit():
    meta, symbols, matrices, sources = rv60.load_inputs()
    calendar = meta['calendar']
    plan = rv60.schedule(meta, symbols)
    benchmark = lab.load()[1].xs('510300.SH', level='symbol')
    decisions = assignments(plan, calendar, matrices, benchmark, meta['pools'])
    rows = decisions.join(outcomes(plan, calendar, matrices), validate='one_to_one')
    if not rows.label.eq('pending').equals(rows.execution.str.startswith('202612')):
        raise ValueError('Unexpected label maturity')
    checks = verify(plan, meta, matrices, benchmark, rows)
    result = evaluate(rows)
    return dict(**result, sources=sources, cutoffs=checks, factor=rv60.FACTOR), rows


if __name__ == '__main__':
    report, detail = audit()
    path = ROOT/'risk_order.csv'
    detail.to_csv(path, index=False)
    report['csv_sha256'] = digest(path)
    (ROOT/'risk_order.json').write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)+'\n')
    print({key: value for key, value in report.items() if key not in ('sections', 'months', 'sources')})
    for key, row in report.get('sections', {}).items():
        print(key, row['months'], round(row['corr'], 3), row['positive'], row['less_loss'],
              *(round(row[field][index]*100, 3) for field in ('vol','drawdown') for index in (0,4)))
