"""CN59: classify factor inputs without testing their returns."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from . import catalog, lab, pool_clock, sources, stock_panel
from .freeze import ROOT, digest


FACTOR_ROOT = Path(__file__).resolve().parents[2] / 'strat-factorResearch'
RAW = {'open', 'high', 'low', 'close', 'volume', 'turnover', 'st', 'adj_factor', 'split', 'dividend', 'suspended'}
SNAPSHOT = '20261215'
TIMING_FIELDS = ('signal_timing', 'execution_timing', 'label_policy')


def decision_cutoff_contract(
    rows: pd.DataFrame,
    decision_day: str,
    *,
    feature_columns: list[str],
    label_columns: list[str] | None = None,
    day_column: str = 'day',
    execution_day: str | None = None,
) -> dict:
    """Validate the time boundary for one factor decision.

    Feature rows must be dated on or before the signal decision.  A later
    execution day is required when execution timing is supplied.  Future
    labels are allowed only as evaluation outputs and may not overlap with the
    feature columns.
    """
    label_columns = list(label_columns or [])
    feature_columns = list(feature_columns)
    missing = sorted((set(feature_columns) | set(label_columns)) - set(rows.columns))
    if day_column not in rows.columns:
        missing.append(day_column)
    if missing:
        raise ValueError(f'Missing temporal contract columns: {sorted(set(missing))}')

    decision = pd.Timestamp(decision_day)
    dates = pd.to_datetime(rows[day_column], errors='coerce')
    invalid_date_rows = int(dates.isna().sum())
    future_feature_rows = int((dates > decision).sum())
    overlap = sorted(set(feature_columns) & set(label_columns))
    execution_ok = True
    if execution_day is not None:
        execution_ok = pd.Timestamp(execution_day) > decision

    return {
        'version': 'decision-cutoff-v1',
        'decision_day': decision.strftime('%Y-%m-%d'),
        'execution_day': execution_day,
        'feature_columns': feature_columns,
        'label_columns': label_columns,
        'feature_latest_day': dates.max().strftime('%Y-%m-%d') if dates.notna().any() else None,
        'invalid_date_rows': invalid_date_rows,
        'future_feature_rows': future_feature_rows,
        'future_labels_allowed': bool(label_columns),
        'feature_label_overlap': overlap,
        'execution_day_after_signal': execution_ok,
        'ok': bool(not invalid_date_rows and not future_feature_rows and not overlap and execution_ok),
        'rule': 'features <= decision day; execution > decision day; future labels are evaluation-only',
    }


def metadata_contract(row: dict, declared: dict | None = None) -> dict:
    """Check whether a factor declares its signal/execution/label policy."""
    effective = dict(row)
    if declared:
        effective.update(declared)
    missing = [field for field in TIMING_FIELDS if field not in effective or not str(effective[field]).strip()]
    return {
        'timing_metadata_missing': missing,
        'timing_contract_ready': not missing,
        'timing_rule': {
            'signal_timing': effective.get('signal_timing'),
            'execution_timing': effective.get('execution_timing'),
            'label_policy': effective.get('label_policy'),
        },
    }


def classify(row):
    deps = set(row.get('deps', []))
    status = str(row.get('status', ''))
    if '未复现' in status:
        result = 'implementation_unverified'
    elif row.get('input_kind') != 'stock':
        result = 'missing_input'
    elif not deps <= RAW:
        result = 'missing_input'
    else:
        result = 'price_trading_input_ready'
    return dict(id=row.get('id'), name=row.get('name_zh'), group=row.get('group'), input_kind=row.get('input_kind'),
                deps=sorted(deps), warmup=int(row.get('warmup', 0)), status=status, classification=result,
                eligible_next=bool(result == 'price_trading_input_ready'))


def point_in_time(manifest, panel):
    days = panel.index.get_level_values('day')
    first_by_year = pd.Series(days, index=days).groupby(days.str[:4]).min()
    checks = []
    for year, pool in sorted(manifest['pools'].items()):
        first = first_by_year.get(year)
        asof = str(pool.get('asof', ''))
        checks.append(dict(year=year, asof=asof, first_day=first, ok=bool(first and asof < first), stocks=len(pool.get('stocks', []))))
    if not all(row['ok'] for row in checks):
        raise ValueError('Point-in-time pool ordering failed')
    return checks


def audit():
    report = catalog.inspect(SNAPSHOT)
    if report['status'] != 'ok':
        raise ValueError('Frozen snapshot is not valid')
    panel, manifest = stock_panel.load(SNAPSHOT)
    if not panel.index.is_unique:
        raise ValueError('Stock panel keys are not unique')
    if not ((panel.high >= panel[['open', 'close']].max(axis=1)) &
            (panel.low <= panel[['open', 'close']].min(axis=1))).all():
        raise ValueError('Stock OHLC relation failed')
    pit = point_in_time(manifest, panel)
    registry_path = FACTOR_ROOT/'factorlab/factor_registry.json'
    registry = json.loads(registry_path.read_text(encoding='utf8'))
    factors = [classify(row) for row in registry]
    source = sources.inspect(factor_repo=FACTOR_ROOT)
    sample_manifest = json.loads((FACTOR_ROOT/'out/data_processing/20261004T054705Z_c9a3ab3e/manifest.json').read_text())
    sample_quality = json.loads((FACTOR_ROOT/'out/data_processing/20261004T054705Z_c9a3ab3e/quality.json').read_text())
    source_ok = source['status'] == 'ok'
    sample_only = (sample_manifest.get('expected_date') == '2024-12-31' and
                   sample_manifest.get('output_frequency') == '1min' and
                   sample_manifest.get('price_basis', '').startswith('declared unadjusted'))
    summary = dict(snapshot=SNAPSHOT, panel_rows=len(panel), stocks=int(panel.index.get_level_values('symbol').nunique()),
                   panel_start=panel.index.get_level_values('day').min(), panel_end=panel.index.get_level_values('day').max(),
                   latest_eligible=len(stock_panel.eligible(panel, panel.index.get_level_values('day').max(), manifest)),
                   factors=len(factors), next_stage=sum(item['eligible_next'] for item in factors),
                   missing_input=sum(item['classification'] == 'missing_input' for item in factors),
                   implementation_unverified=sum(item['classification'] == 'implementation_unverified' for item in factors),
                   source_status=source['status'], sample_quality=sample_quality.get('status'), sample_only=sample_only,
                   next_stage_allowed=bool(source_ok and sample_quality.get('status') == 'passed' and sample_only and all(row['ok'] for row in pit)))
    if not summary['next_stage_allowed']:
        raise ValueError('Factor input Gate failed')
    rows = pd.DataFrame(factors)
    rows['deps'] = rows.deps.map(','.join)
    rows['pit_snapshot'] = SNAPSHOT
    result = dict(sources={**lab.SNAPSHOT, 'factor_registry.json': digest(registry_path),
                           'factor_sources.json': digest(FACTOR_ROOT/'out/data_processing/20261004T054705Z_c9a3ab3e/quality.json')},
                  summary=summary, point_in_time=pit, factors=factors,
                  limitations=source['limitations'], decision='Input Gate passed for price/trading factor returns only; no alpha or live approval.')
    return result, rows


if __name__ == '__main__':
    print(pool_clock.archive('factor_gate', audit)['summary'])
