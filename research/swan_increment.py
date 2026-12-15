"""CN29: conditional risk information, not a tradable return signal."""
import json

import numpy as np
import pandas as pd

from . import risk_order, swan_history
from .freeze import ROOT, digest


KEYS = ['signal', 'execution', 'symbol']
FACTORS = ['rv60', 'market_beta', 'swan']
VERSIONS = {'base': '202007', 'paired': '202308', 'excluded': '202308'}


def residuals(frame):
    ranks = frame.rank().to_numpy()
    design = np.column_stack([np.ones(len(frame)), ranks[:, :2]])
    targets = ranks[:, 2:]
    weights, _, rank, _ = np.linalg.lstsq(design, targets, rcond=None)
    residual = targets - design @ weights
    if (rank != 3 or not np.isfinite(residual).all() or (residual.std(axis=0) < 1e-10).any()
            or not np.allclose(design.T @ residual, 0, atol=1e-7)):
        raise ValueError('Degenerate ranks or non-orthogonal residuals')
    return residual


def lock_groups(history, events):
    if history.duplicated(KEYS).any() or not history.signal.lt(history.execution).all():
        raise ValueError('Invalid signal keys')
    non_covid = []
    for event in events:
        key = 'beta_'+event['peak']
        if history.loc[history.signal < event['confirmed'], key].notna().any():
            raise ValueError('Unconfirmed event')
        if event['trough'] < '20200101' or event['peak'] > '20201231':
            non_covid.append(key)
    if not history[non_covid].count(axis=1).eq(history.strict_ex_covid).all():
        raise ValueError('Inconsistent event exclusions')
    pieces = []
    for version in VERSIONS:
        mask = history.qualified if version == 'base' else history.qualified_ex_covid
        rows = history.loc[mask, KEYS+FACTORS].copy()
        if version == 'excluded':
            rows['swan'] = history.loc[mask, non_covid].mean(axis=1)
        if not np.isfinite(rows[FACTORS]).all().all():
            raise ValueError('Missing factor before scoring')
        for _, group in rows.groupby('signal'):
            scores = group.assign(version=version, residual=residuals(group[FACTORS])[:, 0])
            scores = scores.sort_values(['residual', 'symbol'])
            scores['bucket'] = 1+3*np.arange(len(group))//len(group)
            pieces.append(scores)
    return pd.concat(pieces, ignore_index=True)


def measure(group):
    valid = group[group.label == 'ok']
    counts = valid.bucket.value_counts().reindex([1,2,3], fill_value=0)
    if len(valid) < 40 or counts.min() < 5:
        raise ValueError(f'Insufficient pair coverage: {group.execution.iloc[0]}')
    frame = valid[FACTORS+['drawdown', 'volatility']]
    if not np.isfinite(frame).all().all():
        raise ValueError('Invalid complete label')
    raw = frame.rank().corr()
    partial = np.corrcoef(residuals(frame).T)
    for index, name in enumerate(('drawdown', 'volatility'), start=1):
        precision = np.linalg.inv(raw.loc[FACTORS+[name], FACTORS+[name]].to_numpy())
        check = -precision[2,3]/np.sqrt(precision[2,2]*precision[3,3])
        if not np.isclose(partial[0,index], check, atol=1e-10, rtol=0):
            raise ValueError('Partial correlation cross-check failed')
    drops = valid.groupby('bucket').drawdown.mean()
    return dict(execution=group.execution.iloc[0], pairs=len(valid), lost=len(group)-len(valid),
                rv=raw.at['rv60','drawdown'], market=raw.at['market_beta','drawdown'], raw=raw.at['swan','drawdown'],
                partial=partial[0,1], volatility=partial[0,2], low=drops[1], high=drops[3], spread=drops[3]-drops[1])


def summarize(panel):
    scores = panel[['rv','market','raw','partial','volatility','low','high','spread']].mean().to_dict()
    return dict(months=len(panel), pairs=int(panel.pairs.sum()), lost=int(panel.lost.sum()),
                positive=int(panel.partial.gt(0).sum()), **scores)


def evaluate(rows, version):
    pending = rows.label.eq('pending')
    if not pending.equals(rows.execution.str.startswith('202612')) or not pending.any():
        raise ValueError('Label maturity mismatch')
    mature = rows[~pending]
    lost = mature.label.ne('ok').groupby(mature.bucket).agg(['sum', 'size'])
    if (lost['sum'] > .05*lost['size']).any():
        raise ValueError('Excess missing labels by group')
    panel = pd.DataFrame([measure(group) for _, group in mature.groupby('execution')])
    expected = pd.period_range(VERSIONS[version]+'01', '20261130', freq='M').strftime('%Y%m').tolist()
    if panel.execution.str[:6].tolist() != expected:
        raise ValueError('Incomplete evaluation period')
    year = panel.execution.str[:4]
    slices = {'full': panel}
    if version == 'base':
        slices.update(early=panel[year < '2022'], late=panel[year >= '2022'])
        slices.update({'without'+key: panel[year != key] for key in year.unique()})
    sections = {name: summarize(piece) for name, piece in slices.items()}
    failures = [name for name, row in sections.items() if row['partial'] <= 0 or row['spread'] <= 0]
    full = sections['full']
    if version != 'paired':
        if full['partial'] < .05:
            failures.append('partial')
        if full['positive']*5 < full['months']*3:
            failures.append('positive')
        if full['spread'] < .005:
            failures.append('spread')
    sections.update({name: summarize(piece) for name, piece in panel.groupby(year)})
    return dict(sections=sections, failures=failures, pending=int(pending.sum()), missing=lost.to_dict('index'),
                months=panel.to_dict('records'))


def audit():
    history_report, history = swan_history.audit()
    events = history_report['events']
    locked = lock_groups(history, events)
    for cutoff in ('20210630', '20241231', '20251031'):
        prefix = history[history.signal <= cutoff]
        expected = locked[locked.signal <= cutoff].reset_index(drop=True)
        pd.testing.assert_frame_equal(expected, lock_groups(prefix, events), check_exact=True)
        changed = history.copy()
        changed.loc[changed.signal > cutoff, FACTORS] *= -2
        shock = lock_groups(changed, events)
        pd.testing.assert_frame_equal(expected, shock[shock.signal <= cutoff].reset_index(drop=True), check_exact=True)
    label_report, labels = risk_order.audit()
    if history_report['sources'] != label_report['sources'] or not history[KEYS].equals(labels[KEYS]):
        raise ValueError('Signals and labels use different inputs')
    if not history.rv60.equals(labels.value) or not labels.loc[labels.label.eq('ok'), 'through'].gt(
            labels.loc[labels.label.eq('ok'), 'execution']).all():
        raise ValueError('Inconsistent RV60 or label timing')
    rows = locked.merge(labels[KEYS+['label','through','drawdown','volatility']], on=KEYS, how='left', validate='m:1')
    if rows.label.isna().any() or rows.duplicated(KEYS+['version']).any():
        raise ValueError('Lost or duplicate signal')
    paired = rows[rows.version == 'paired'].set_index(KEYS).sort_index()
    excluded = rows[rows.version == 'excluded'].set_index(KEYS).sort_index()
    controls = ['market_beta','rv60','label','drawdown','volatility']
    pd.testing.assert_frame_equal(paired[controls], excluded[controls], check_exact=True)
    results = {key: evaluate(rows[rows.version == key], key) for key in VERSIONS}
    return dict(versions=results, passed=not any(item['failures'] for item in results.values()),
                sources=history_report['sources'], changed=int(paired.swan.sub(excluded.swan).abs().gt(1e-12).sum())), rows


if __name__ == '__main__':
    report, detail = audit()
    path = ROOT/'swan_increment.csv'
    detail.to_csv(path, index=False)
    report['csv_sha256'] = digest(path)
    (ROOT/'swan_increment.json').write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)+'\n')
    for name, result in report['versions'].items():
        print(name, result['sections']['full'], result['failures'])
