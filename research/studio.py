"""Loopback-only research studio. No shell, broker, download or forward-record operations."""
import argparse
import gzip
import hashlib
import json
import math
import numbers
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.parse import unquote
from uuid import uuid4
from zoneinfo import ZoneInfo

import pandas as pd

from . import (attribution, candidate_attribution, candidate_execution, catalog, cn61, cn65, cn66, cn67, cn68, defensive_gate, equity_rank, etf_capital, etf_frequency, etf_funding, etf_timing, events, exit_capital, exit_events, exposure_audit, factor_gate, factor_input_audit, index_support, index_track, lab, pool_budget, pool_cash, pool_clock,
               index_volume, paper_index, pool_rank, pool_risk, provenance, rank_pairs, registry as experiment_registry, risk_forecast, risk_order, risk_replay, rv60, sources,
               limit_gaps, paper_etf, performance, free_source_audit, route_b_official_extract, route_b_source_audit, route_b_visibility, strategy_catalog, swan_history, swan_increment, forward_status, forward_preflight, forward_cn83, forward_cn83_preflight,
               cn92, organization, program, roadmap, route_b_gate, identity_evidence_matrix, health,
               route_b_corporate_action_matrix,
               route_b_ftshare_coverage,
               cn76_holdout, paper_snapshot, paper_account, experiment_runner)
from .forward import checksum
from .freeze import ROOT, digest

HERE = Path(__file__).resolve().parent
STORE = ROOT/'studio'
HOST = '127.0.0.1:8876'
TARGET_ZONE = ZoneInfo('Asia/Shanghai')
ALLOWED_HOSTS = {HOST, 'localhost:8876', '[::1]:8876'}
ALLOWED_ORIGINS = {'http://'+host for host in ALLOWED_HOSTS if not host.startswith('[')}
POOL = ThreadPoolExecutor(max_workers=1)
MUTEX = Lock()
REPLAY_LOCK = Lock()
REPLAYS = {'defensive_gate': defensive_gate.audit, 'exit_capital': exit_capital.audit, 'exit_events': exit_events.audit,
           'equity_rank': equity_rank.audit, 'etf_funding': etf_funding.audit, 'factor_gate': factor_gate.audit, 'rank_pairs': rank_pairs.audit,
           'etf_timing': etf_timing.audit, 'pool_clock': pool_clock.audit, 'pool_cash': pool_cash.audit,
           'pool_budget': pool_budget.audit, 'rv60': rv60.audit, 'risk_order': risk_order.audit,
           'pool_rank': pool_rank.audit, 'pool_risk': pool_risk.audit, 'risk_forecast': risk_forecast.audit, 'risk_replay': risk_replay.audit,
           'swan_history': swan_history.audit, 'swan_increment': swan_increment.audit, 'index_track': index_track.audit,
           'index_support': index_support.audit,
           index_volume.ARCHIVE_NAME: index_volume.audit,
           'etf_frequency': etf_frequency.audit,
           'cn61': cn61.audit, 'cn65': cn65.audit, 'cn66': cn66.audit, 'cn67': cn67.audit,
           'cn68': cn68.audit, 'limit_gaps': limit_gaps.audit}
CONTROL_PLANE_FILES = (
    'branches.json', 'routes.json', 'experiments.json', 'program.json',
    'roadmap.json', 'strategy_catalog.json', 'ROADMAP.md', 'WORKBENCH.md',
    'EXTERNAL_COMPONENTS.md',
)
ARCHIVE = {'index.html', 'forward.html', 'audit.json', *re.findall(r'href="([a-z_0-9]+\.csv)"',
           (HERE/'workbench.html').read_text())}
VERSION = checksum({path.name: digest(path) for path in [*HERE.glob('*.py'), *HERE.glob('CN*-plan.md'),
                                                       HERE/'CN14.lock.json', HERE/'ARCHITECTURE.md',
                                                       HERE/'PLATFORM_COMPARISON.md', HERE/'ROADMAP_AB.md',
                                                       HERE/'EXTERNAL_COMPONENTS.md',
                                                       HERE/'STRATEGY_RESULTS.md',
                                                       HERE/'CN92.md', HERE/'CN92-plan.md',
                                                       HERE/'RESEARCH_PLAYBOOK.md',
                                                       HERE/'ROUTE_A_SELECTION.md',
                                                       HERE/'PROGRAM.md', HERE/'program.json',
                                                       HERE/'ROADMAP.md', HERE/'roadmap.json', HERE/'roadmap.py',
                                                       HERE/'strategy_catalog.json', HERE/'routes.json',
                                                       HERE/'branches.json', HERE/'experiments.json',
                                                       HERE/'etf_distributions.csv', HERE/'dividend_notices.csv', HERE/'factor_input_audit.py',
                                                       HERE/'CN101-factor-input-audit.md', HERE/'CN102-price-factor-causality.md',
                                                       HERE/'studio.html']})
PRESETS = {'CN21': ['DS', 'BR', 'RV', 'ML'], 'CN22': ['ML', 'FIX'], 'CN23': ['DS'], 'CN21MIX': ['DS', 'ML'],
           **{'CN21'+key: [key] for key in ('DS', 'BR', 'RV', 'ML')}}
SERVER_ROUTES = []
SERVER_BRANCHES = []
SERVER_EXPERIMENTS = []
REGISTRY_HASH = ''


def validate_branches(branches, routes):
    owners = [branch['id'] for branch in branches]
    nodes = [node['id'] for node in routes]
    evidence = [key for branch in branches for key in branch['evidence']]
    if (len(set(owners)) != len(owners) or len(set(nodes)) != len(nodes)
            or sorted(evidence) != sorted(nodes) or not PRESETS.keys() <= set(nodes)):
        raise ValueError('分支或节点重复、证据归属不唯一或实验入口缺失')
    for branch in branches:
        if (not re.fullmatch('[a-z]+', branch['id']) or not branch['evidence']
                or set(branch['sizes']) != set(map(str, lab.CAPITALS))
                or not all(branch.get(key) for key in ('name', 'stage', 'why', 'baseline', 'reuse', 'needs', 'next', 'stop'))):
            raise ValueError(f"分支登记不完整：{branch['id']}")


def stamp():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def control_plane_fingerprint(root: Path = HERE) -> str:
    values = {}
    for name in CONTROL_PLANE_FILES:
        path = Path(root) / name
        values[name] = digest(path) if path.is_file() else None
    return checksum(values)


def control_plane_status(server) -> dict:
    current = control_plane_fingerprint()
    stale = current != server.control_plane_hash
    return {
        'loaded_at': server.control_plane_loaded_at,
        'loaded_hash': server.control_plane_hash,
        'current_hash': current,
        'stale': stale,
        'read_only': True,
        'message': '控制面已变化，请重启工作台后再运行实验。' if stale else '控制面与工作台缓存一致。',
    }


def research_runs() -> dict:
    """Return verified experiment receipts, separate from strategy performance."""
    summary = experiment_runner.summary()
    try:
        registry = json.loads(experiment_runner.DEFAULT_REGISTRY.read_text(encoding='utf8'))
        current_status = {
            row['id']: row.get('status')
            for row in registry.get('experiments', [])
            if isinstance(row, dict) and row.get('id')
        }
    except (OSError, json.JSONDecodeError, AttributeError):
        current_status = {}
    rows = []
    for row in summary['runs']:
        item = dict(row)
        if row.get('status') != 'invalid':
            manifest = experiment_runner.verify_manifest(Path(row['manifest_path']))
            protocol = manifest.get('protocol') if isinstance(manifest.get('protocol'), dict) else {}
            item.update({
                'registry_status': current_status.get(
                    manifest.get('experiment_id'), protocol.get('registry_status')),
                'receipt_registry_status': protocol.get('registry_status'),
                'started': manifest.get('started'),
                'finished': manifest.get('finished'),
                'artifact_count': len(manifest.get('artifacts', [])),
                'manifest_sha256': manifest.get('manifest_sha256'),
                'future_returns_recorded': False,
                'promoted': False,
            })
        rows.append(item)
    latest_indexes = {}
    for index, row in enumerate(rows):
        if row.get('status') == 'invalid':
            continue
        experiment_id = row.get('experiment_id')
        sort_key = (row.get('finished') or row.get('started') or '', row.get('manifest_path') or '')
        previous = latest_indexes.get(experiment_id)
        if previous is None or sort_key > latest_indexes[experiment_id][0]:
            latest_indexes[experiment_id] = (sort_key, index)
    latest_index_set = {value[1] for value in latest_indexes.values()}
    for index, row in enumerate(rows):
        row['latest_verified'] = index in latest_index_set
    latest_runs = [row for index, row in enumerate(rows) if index in latest_index_set]
    return {
        'version': 'research-runs-v1',
        'read_only': True,
        'formal_strategy': False,
        'future_returns_recorded': False,
        'broker_order_submitted': False,
        'promotion_allowed': False,
        'valid': sum(row.get('status') != 'invalid' for row in rows),
        'invalid': sum(row.get('status') == 'invalid' for row in rows),
        'runs': rows,
        'latest_runs': latest_runs,
        'historical_count': max(0, len(rows) - len(latest_runs)),
        'note': '运行 receipt 只表示实验审计，不代表策略净值、收益或准入。',
    }


def save(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile('w', dir=path.parent, delete=False, encoding='utf8') as stream:
        json.dump(payload, stream, ensure_ascii=False, allow_nan=False)
    Path(stream.name).replace(path)


def _json_safe(value):
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, numbers.Real):
        if not math.isfinite(float(value)):
            return None
        return value.item() if hasattr(value, 'item') else value
    if hasattr(value, 'item'):
        return value.item()
    return value


def records(prefix):
    return sorted((json.loads(path.read_text()) for path in STORE.glob(prefix+'-*.json')),
                  key=lambda row: row['created'], reverse=True)


def _paper_target_metadata(snapshot, generated_at, source_hash, kind, capital, policy,
                           signal, execution, weights, rows):
    identity = {
        'asof': snapshot,
        'capital': capital,
        'execution': execution,
        'kind': kind,
        'policy': policy,
        'rows': rows,
        'signal': signal,
        'source_hash': source_hash,
        'weights': weights,
    }
    return {
        'asof': snapshot,
        'generated_at': generated_at,
        'source_hash': source_hash,
        'freshness': 'frozen',
        'target_id': f'{kind}:{checksum(identity)}',
    }


def _frozen_source_hash(snapshot):
    _, manifest, source = paper_snapshot.frozen_snapshot(snapshot)
    source_hash = manifest.get('sha256')
    if not source_hash or digest(source) != source_hash:
        raise ValueError('Frozen paper target source hash mismatch')
    return source_hash


@lru_cache(maxsize=1)
def paper_targets():
    snapshot = lab.validation.DEVELOPMENT_END
    generated_at = datetime.now(TARGET_ZONE).isoformat(timespec='seconds')
    source_hash = _frozen_source_hash(snapshot)
    targets = []
    for capital in lab.CAPITALS:
        for policy in ('P0', 'P3'):
            table, report = paper_etf.build_preview(snapshot, capital, policy, frozen=True)
            rows = []
            for row in table.itertuples(index=False):
                rows.append({
                    'symbol': str(row.symbol),
                    'weight': float(row.weight),
                    'qty': int(round(row.qty)),
                    'rounded_weight': float(row.rounded_weight),
                    'cost': float(row.cost),
                    'status': str(row.status),
                })
            target = {
                'capital': capital,
                'policy': policy,
                'signal': report['signal'],
                'execution': report['execution_days'][1],
                'source': report['source'],
                'weights': {str(symbol): float(weight) for symbol, weight in report['weights'].items()},
                'cash_weight': float(max(0., 1. - sum(report['weights'].values()))),
                'reason_code': report.get('reason_code'),
                'reason': report.get('reason'),
                'rows': rows,
            }
            target.update(_paper_target_metadata(
                snapshot, generated_at, source_hash, 'etf', capital, policy,
                target['signal'], target['execution'], target['weights'], rows,
            ))
            targets.append(target)
    return {'snapshot': snapshot, 'asof': snapshot, 'generated_at': generated_at,
            'source_hash': source_hash, 'freshness': 'frozen', 'read_only': True,
            'broker_order_submitted': False,
            'targets': targets,
            'note': '冻结快照纸面目标；不代表当前行情，不连接券商，不提交订单。'}


@lru_cache(maxsize=1)
def paper_index_targets():
    snapshot = lab.validation.DEVELOPMENT_END
    generated_at = datetime.now(TARGET_ZONE).isoformat(timespec='seconds')
    source_hash = _frozen_source_hash(snapshot)
    policies = ('B', 'T', 'CT', 'S', 'VP')
    targets = []
    for capital in lab.CAPITALS:
        for policy in policies:
            table, report = paper_index.build_preview(snapshot, capital, policy, frozen=True)
            rows = []
            for row in table.itertuples(index=False):
                rows.append({
                    'symbol': str(row.symbol),
                    'weight': float(row.weight),
                    'qty': int(round(row.qty)),
                    'rounded_weight': float(row.rounded_weight),
                    'cost': float(row.cost),
                    'status': str(row.status),
                })
            target = {
                'capital': capital,
                'policy': report['policy'],
                'signal': report['signal'],
                'execution': report['execution'],
                'source': report['source'],
                'weights': {str(symbol): float(weight) for symbol, weight in report['weights'].items()},
                'cash_weight': float(max(0., 1. - sum(report['weights'].values()))),
                'reason_code': report.get('reason_code'),
                'reason': report.get('reason'),
                'policy_rule': report.get('policy_rule'),
                'rows': rows,
            }
            target.update(_paper_target_metadata(
                snapshot, generated_at, source_hash, 'index', capital, report['policy'],
                target['signal'], target['execution'], target['weights'], rows,
            ))
            targets.append(target)
    return {
        'snapshot': snapshot,
        'asof': snapshot,
        'generated_at': generated_at,
        'source_hash': source_hash,
        'freshness': 'frozen',
        'read_only': True,
        'broker_order_submitted': False,
        'targets': targets,
        'volume_proxy_boundary': report['volume_proxy_boundary'],
        't1_boundary': report['t1_boundary'],
        'note': '冻结快照宽基指数纸面目标；VP 只是成交额共振代理，不代表观测到国家队买入。',
    }


def route_a_status():
    """Aggregate Route A readiness without creating signals or future returns."""
    forward = forward_status.status_payload()
    try:
        candidate_forward = forward_cn83.status()
    except (OSError, ImportError, KeyError, ValueError, TypeError, json.JSONDecodeError) as error:
        candidate_forward = {'status': 'missing', 'error': f'{type(error).__name__}: {error}'}
    try:
        paper = paper_targets()
    except (OSError, ImportError, KeyError, ValueError, TypeError) as error:
        paper = {'status': 'missing', 'error': f'{type(error).__name__}: {error}'}
    try:
        index_paper = paper_index_targets()
    except (OSError, ImportError, KeyError, ValueError, TypeError) as error:
        index_paper = {'status': 'missing', 'error': f'{type(error).__name__}: {error}'}
    try:
        observation = json.loads((ROOT/'candidate_observation.json').read_bytes())
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        observation = {'status': 'missing'}
    candidate = candidate_execution.latest()
    index_event_files = [ROOT/'index_events.csv', ROOT/'index_events.parquet',
                         HERE/'index_events.csv', HERE/'index_events.parquet']
    index_event_path = next((path for path in index_event_files if path.is_file()), None)
    ledger_path = ROOT/'candidate_execution_ledger.jsonl'
    ledger = []
    ledger_error = None
    if ledger_path.is_file():
        try:
            ledger = [json.loads(line) for line in ledger_path.read_text(encoding='utf8').splitlines() if line.strip()]
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
            ledger_error = f'{type(error).__name__}: {error}'
    matches = [row for row in ledger if row.get('signal') == candidate.get('signal')]
    entry = matches[-1] if len(matches) == 1 else None
    source_hash_match = bool(entry and entry.get('source_sha256') == candidate.get('output_sha256'))
    signal_match = bool(entry and entry.get('signal') == candidate.get('signal'))
    execution_match = bool(entry and entry.get('execution') == candidate.get('planned_execution'))
    ledger_consistent = not ledger_error and len(matches) == 1 and source_hash_match and signal_match and execution_match
    if forward['complete']:
        readiness, decision = 'complete', 'CN14 前瞻档案已完成；仍需按独立准入 Gate 复核。'
    elif forward['missing']:
        readiness, decision = 'blocked', 'CN14 存在漏月；按规则不可补录，Route A 不能进入完整前瞻评价。'
    else:
        readiness, decision = 'wait', '等待首次真实 CN14 月末封存；当前只保存冻结目标和执行可行性，不记录未来收益。'
    paper_targets_list = paper.get('targets', [])
    return {
        'protocol': 'route-a-readiness-v1',
        'status': readiness,
        'readiness': readiness,
        'decision': decision,
        'next_action': forward['next_action'],
        'read_only': True,
        'broker_order_submitted': False,
        'future_returns_recorded': False,
        'forward': {
            'recorded_count': forward['recorded_count'],
            'total': len(forward['months']),
            'next_action': forward['next_action'],
            'estimated_window': forward['estimated_window'],
            'missing': forward['missing'],
        },
        'candidate_forward': {
            'protocol': candidate_forward.get('protocol', 'CN83-FWD1'),
            'target_key': candidate_forward.get('target_key'),
            'recorded_count': candidate_forward.get('recorded_count', 0),
            'total': len(candidate_forward.get('months', [])),
            'missing': candidate_forward.get('missing', []),
            'next_action': candidate_forward.get('next_action'),
            'read_only': candidate_forward.get('read_only', True),
            'future_returns_recorded': candidate_forward.get('future_returns_recorded', False),
            'broker_order_submitted': candidate_forward.get('broker_order_submitted', False),
            'error': candidate_forward.get('error'),
        },
        'paper': {
            'status': paper.get('status', 'ready'),
            'snapshot': paper.get('snapshot'),
            'signals': sorted({row.get('signal') for row in paper_targets_list if row.get('signal')}),
            'executions': sorted({row.get('execution') for row in paper_targets_list if row.get('execution')}),
            'target_groups': len(paper_targets_list),
            'read_only': paper.get('read_only', True),
            'broker_order_submitted': paper.get('broker_order_submitted', False),
        },
        'index_paper': {
            'status': index_paper.get('status', 'ready'),
            'snapshot': index_paper.get('snapshot'),
            'target_groups': len(index_paper.get('targets', [])),
            'read_only': index_paper.get('read_only', True),
            'broker_order_submitted': index_paper.get('broker_order_submitted', False),
        },
        'candidate': {
            'status': candidate.get('status', 'ready'),
            'signal': candidate.get('signal'),
            'planned_execution': candidate.get('planned_execution'),
            'policies': sorted(candidate.get('policies', {})),
            'ledger_entries': len(ledger),
            'matching_ledger_entries': len(matches),
            'source_hash_match': source_hash_match,
            'signal_match': signal_match,
            'execution_match': execution_match,
            'ledger_consistent': ledger_consistent,
            'future_returns_recorded': candidate.get('future_returns_recorded', False),
            'future_data_check': candidate.get('future_data_check'),
            'ledger_error': ledger_error,
        },
        'event_trigger': {
            'status': 'audit_only',
            'candidate_execution': {
                'signal': candidate.get('signal'),
                'planned_execution': candidate.get('planned_execution'),
                'ledger_entries': len(ledger),
                'ledger_consistent': ledger_consistent,
                'read_only': True,
                'future_returns_recorded': False,
                'broker_order_submitted': False,
            },
            'public_index_events': {
                'status': 'unvalidated' if index_event_path else 'missing',
                'file': index_event_path.name if index_event_path else None,
                'template': 'research/index_events_template.csv',
                'required_fields': [
                    'event_id', 'published_at', 'effective_at', 'instrument',
                    'action', 'amount', 'source', 'source_ref',
                ],
                'visibility_rule': 'published_at <= signal_at',
                'note': ('已发现事件文件但尚未通过点时验证；不进入回测。' if index_event_path else
                         '没有可审计的公开宽基/国家队事件表；模板不是历史数据，不生成事件信号。'),
            },
        },
        'observation': {
            'status': observation.get('status', 'ready'),
            'signal': observation.get('signal'),
            'future_returns_recorded': observation.get('future_returns_recorded', False),
            'broker_order_submitted': observation.get('broker_order_submitted', False),
        },
        'note': 'Route A readiness 只聚合已有冻结产物，不生成信号、不读取未来收益、不提交订单。',
    }


def _state_payload(server):
    return dict(routes=server.routes, branches=server.branches, presets=PRESETS,
                catalog=server.strategy_catalog, experiments=server.experiments,
                program=server.program,
                performance_coverage=server.performance_coverage,
                registry_hash=REGISTRY_HASH, data_health=server.data_health,
                source_health=server.source_health, identity=server.identity,
                identity_gate=server.identity_gate,
                identity_evidence_matrix=server.identity_evidence_matrix,
                route_b_corporate_action_matrix=server.route_b_corporate_action_matrix,
                route_b_rights_evidence=server.route_b_rights_evidence,
                route_b_official_extract=server.route_b_official_extract,
                route_b_visibility=server.route_b_visibility,
                route_b_source_audit=server.route_b_source_audit,
                route_b_ftshare_coverage=server.route_b_ftshare_coverage,
                route_b_free_sources=server.route_b_free_sources,
                route_b_gate=server.route_b_gate,
                health=server.health,
                factor_input_audit=server.factor_input_audit,
                organization=server.organization,
                research_runs=server.research_runs,
                experiment_plan=server.experiment_plan,
                roadmap=server.roadmap,
                route_a_status=server.route_a_status,
                cn92=server.cn92,
                candidate_observation=server.candidate_observation, models=lab.MODELS,
                paper_account=server.paper_account,
                snapshots=server.snapshots,
                jobs=server.jobs, notes=server.notes, version=VERSION,
                end=lab.validation.DEVELOPMENT_END)


def _state_response(server):
    control_plane = control_plane_status(server)
    key = (control_plane['current_hash'], control_plane['stale'])
    if getattr(server, 'state_response_key', None) != key:
        payload = {**server.state_payload, 'control_plane': control_plane}
        server.state_response_body = json.dumps(
            _json_safe(payload), ensure_ascii=False, allow_nan=False).encode()
        server.state_response_key = key
    return server.state_response_body


def capital_adaptive_diagnostic(key=None):
    report_path = ROOT / 'capital_adaptive_replay.json'
    csv_path = ROOT / 'capital_adaptive_replay.csv'
    curves_path = ROOT / 'capital_adaptive_replay_curves.json'
    report = json.loads(report_path.read_bytes())
    if digest(csv_path) != report.get('csv_sha256'):
        raise ValueError('CN99 CSV fingerprint mismatch')
    if digest(curves_path) != report.get('curves_sha256'):
        raise ValueError('CN99 curves fingerprint mismatch')
    frame = pd.read_csv(csv_path)
    required = {'variant', 'policy', 'capital', 'scenario', 'cagr', 'max_drawdown',
                'average_cash', 'trades', 'fees'}
    if not required <= set(frame.columns) or frame.empty:
        raise ValueError('CN99 replay is incomplete')
    result = {'report': report, 'rows': json.loads(frame.to_json(orient='records')),
              'curve_keys': []}
    if key is not None:
        curves = json.loads(curves_path.read_bytes())
        if key not in curves:
            raise KeyError(key)
        result['curve'] = curves[key]
    else:
        result['curve_keys'] = list(json.loads(curves_path.read_text(encoding='utf8')).keys())
    return result


def candidate_etf_diagnostic(report_path=None, csv_path=None):
    """Return the isolated CN74 candidate replay after verifying its CSV hash."""
    report_path = Path(report_path) if report_path else ROOT / 'etf_candidate_backtest.json'
    csv_path = Path(csv_path) if csv_path else ROOT / 'etf_candidate_backtest.csv'
    report = json.loads(report_path.read_text(encoding='utf8'))
    if digest(csv_path) != report.get('csv_sha256'):
        raise ValueError('CN74 candidate CSV fingerprint mismatch')
    frame = pd.read_csv(csv_path)
    required = {'candidate', 'capital', 'scenario', 'cagr', 'max_drawdown',
                'average_candidate', 'average_cash', 'fees', 'trades'}
    if not required <= set(frame.columns) or frame.empty:
        raise ValueError('CN74 candidate replay is incomplete')
    return {
        'report': report,
        'rows': json.loads(frame.to_json(orient='records')),
        'read_only': True,
        'formal_strategy': False,
        'note': 'CN74 隔离候选诊断；不替换正式策略，不提交订单。',
    }


def text(value, limit):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
        raise ValueError(f'请输入 1–{limit} 个字符')
    return value.strip()


def lock_only_difference(report, rows, archived):
    before, after = archived.get('sources', {}), report.get('sources', {})
    field = 'CN14.lock.json'
    if field not in before or field not in after:
        return False
    if before[field] == after[field] or {**before, field: after[field]} != after:
        return False
    comparison = dict(report, sources=before)
    if 'source_sha256' in rows:
        if report['source_sha256'] != checksum(after) or not rows.source_sha256.eq(checksum(after)).all():
            return False
        comparison['source_sha256'] = checksum(before)
        detail = rows.assign(source_sha256=checksum(before)).to_csv(index=False).encode()
        comparison['csv_sha256'] = hashlib.sha256(detail).hexdigest()
    return comparison == archived


def reproduce(name):
    if not isinstance(name, str) or name not in REPLAYS:
        raise ValueError('只支持已登记的审计')
    if not REPLAY_LOCK.acquire(blocking=False):
        raise ValueError('正在复算另一项审计，请稍后再试')
    try:
        report, rows = REPLAYS[name]()
        precision = '%.10g' if name in ('index_track', 'index_support', 'etf_frequency') else None
        fingerprint = hashlib.sha256(rows.to_csv(index=False, float_format=precision).encode()).hexdigest()
        report['csv_sha256'] = fingerprint
        archived = json.loads((ROOT/f'{name}.json').read_bytes())
        report = json.loads(json.dumps(report, allow_nan=False))
        if digest(ROOT/f'{name}.csv') != archived['csv_sha256']:
            raise ValueError('本机明细与归档摘要不一致')
        if report != archived:
            if lock_only_difference(report, rows, archived):
                return dict(rows=len(rows), sha256=fingerprint, checked=stamp(), exact=False,
                            previous=archived['sources']['CN14.lock.json'], current=report['sources']['CN14.lock.json'])
            raise ValueError('复算与本机明细或汇总不一致，原文件未改动')
        return dict(rows=len(rows), sha256=fingerprint, checked=stamp(), exact=True)
    finally:
        REPLAY_LOCK.release()


def finish(job, error=None):
    run_dir = STORE/'runs'/job['id']
    manifest_path = run_dir/'manifest.json'
    job.update(status='failed' if error else 'done', finished=stamp(), progress=error or '已完成')
    try:
        files = {name: run_dir/(name + ('.json' if name == 'result' else '.csv'))
                 for name in ('result', 'trades', 'cash', 'events')}
        if error:
            files = {name: path for name, path in files.items() if path.is_file()}
        outputs = provenance.artifact_hashes(files, STORE)
        manifest = provenance.build_manifest(job=job, status=job['status'], started=job.get('started'),
                                             finished=job['finished'], inputs=job.get('inputs', {}),
                                             outputs=outputs, error=error)
        save(manifest_path, manifest)
        job.update(manifest_hash=digest(manifest_path), artifact_dir=str(run_dir.relative_to(STORE)))
        if not error:
            job.update({name+'_hash': item['sha256'] for name, item in outputs.items()})
    except OSError as failure:
        job.update(status='failed', progress=f'无法保存审计文件：{type(failure).__name__}')
    save(STORE/f"job-{job['id']}.json", job)


def execute(job):
    path = STORE/f"job-{job['id']}.json"
    run_dir = STORE/'runs'/job['id']

    def progress(message):
        job.update(status='running', progress=message)
        save(path, job)

    try:
        job['started'] = stamp()
        job['inputs'] = provenance.snapshot_inputs(job['snapshot'], ROOT/'cache'/job['development_end'], ROOT)
        progress('检查冻结输入')
        save(run_dir/'manifest.json', provenance.build_manifest(
            job=job, status='running', started=job['started'], finished=None, inputs=job['inputs'], outputs={}))
        invalid = [name for name, item in job['inputs'].items() if item['sha256'] != item['expected_sha256']]
        if invalid:
            raise ValueError('快照校验失败：' + ', '.join(invalid))
        cash_log, ledger_log = [], []
        result, trades = lab.experiment(job['selected'], job['blend'], progress, cash_log=cash_log,
                                        ledger_log=ledger_log)
        data = run_dir/'result.json'
        trades_path = run_dir/'trades.csv'
        trades.to_csv(trades_path, index=False)
        cash = run_dir/'cash.csv'
        cash_frame = pd.concat(cash_log, ignore_index=True)
        cash_frame.to_csv(cash, index=False, na_rep='0', float_format='%.12g')
        event_path = run_dir/'events.csv'
        journal = events.build_events(result, trades, pd.concat(ledger_log, ignore_index=True))
        journal.to_csv(event_path, index=False, float_format='%.17g')
        save(data, result)
    except Exception as error:
        finish(job, f'{type(error).__name__}: {error}')
    else:
        finish(job)


def submit(payload):
    selected = payload.get('selected')
    blend = payload.get('blend')
    if (not isinstance(selected, list) or not selected or not all(isinstance(key, str) for key in selected)
            or not set(selected) <= set(lab.MODELS)-{'V','EQ6'} or len(set(selected)) != len(selected)):
        raise ValueError('请至少选一项新方法，不能重复')
    if (not isinstance(blend, dict) or not set(blend) <= {'V','EQ6', *selected}
            or not all(type(value) is int and 0 < value <= 100 for value in blend.values())
            or (blend and (len(blend) < 2 or sum(blend.values()) != 100))):
        raise ValueError('组合至少两项，整数百分比合计须为 100')
    parent = payload.get('parent')
    if not isinstance(parent, str) or parent not in PRESETS:
        raise ValueError('此节点没有对应的实验实现，只可查阅和复盘')
    registered = next((item for item in SERVER_EXPERIMENTS if item['id'] == parent), None)
    branch_id = next(item['id'] for item in SERVER_BRANCHES if parent in item['evidence'])
    with MUTEX:
        if sum(row['status'] in ('queued','running') for row in records('job')) >= 5:
            raise ValueError('本机队列已满，请稍后再试')
        job = dict(id=uuid4().hex, created=stamp(), title=text(payload.get('title'), 100),
                   selected=selected, blend=blend, parent=parent, branch_id=branch_id,
                   experiment_id=parent if registered else None,
                   registry_status='registered' if registered else 'historical_unregistered_route',
                   registry_hash=REGISTRY_HASH, version=VERSION, snapshot=lab.SNAPSHOT,
                   development_end=lab.validation.DEVELOPMENT_END,
                   status='queued', progress='排队中', schema_version=provenance.SCHEMA_VERSION,
                   **provenance.run_settings())
        save(STORE/f"job-{job['id']}.json", job)
        POOL.submit(execute, job.copy())
    return job


def _response_body(content, kind, accept_encoding):
    if (kind == 'application/json' and 'gzip' in (accept_encoding or '').lower()
            and len(content) >= 8192):
        compressed = gzip.compress(content, compresslevel=1, mtime=0)
        if len(compressed) < len(content):
            return compressed, True
    return content, False


def _cached_json_body(server, cache_name, key, value):
    cache = getattr(server, cache_name, {})
    cached = cache.get(key)
    if cached is not None and cached[0] is value:
        return cached[1]
    content = json.dumps(_json_safe(value), ensure_ascii=False, allow_nan=False).encode()
    cache[key] = (value, content)
    while len(cache) > 3:
        cache.pop(next(iter(cache)))
    setattr(server, cache_name, cache)
    return content


def _strategy_result_body(server, capital, scenario):
    contract = performance.result_contract(capital, scenario)
    return _cached_json_body(server, 'strategy_result_http_cache', (capital, scenario), contract)


def _performance_body(server, capital, scenario):
    payload = performance.read(capital, scenario)
    return _cached_json_body(server, 'performance_http_cache', (capital, scenario), payload)


class Handler(BaseHTTPRequestHandler):
    def send(self, content, kind='application/json', code=200):
        if not isinstance(content, bytes):
            content = json.dumps(_json_safe(content), ensure_ascii=False, allow_nan=False).encode()
        content, compressed = _response_body(content, kind, self.headers.get('Accept-Encoding'))
        self.send_response(code)
        self.send_header('Content-Type', kind+'; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        if compressed:
            self.send_header('Content-Encoding', 'gzip')
            self.send_header('Vary', 'Accept-Encoding')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.headers.get('Host') not in ALLOWED_HOSTS:
            return self.send_error(403)
        if self.path == '/':
            return self.send((HERE/'studio.html').read_bytes(), 'text/html')
        if self.path == '/dividend-notices.csv':
            return self.send((HERE/'dividend_notices.csv').read_bytes(), 'text/csv')
        match = re.fullmatch(r'/api/performance/(10000|100000|1000000)/(base|stress|delay)', self.path)
        if match:
            try:
                return self.send(_performance_body(self.server, int(match[1]), match[2]))
            except (OSError, KeyError, ValueError, TypeError):
                return self.send({'error': '净值文件缺失或校验不符，请运行 python3 -m research.performance'}, code=409)
        match = re.fullmatch(r'/api/strategy-results/(10000|100000|1000000)/(base|stress|delay)', self.path)
        if match:
            try:
                return self.send(_strategy_result_body(self.server, int(match[1]), match[2]))
            except (OSError, KeyError, ValueError, TypeError):
                return self.send({'error': '策略结果合同缺失或校验不符，请运行 python3 -m research.performance'}, code=409)
        if self.path == '/api/performance-status':
            return self.send(performance.cache_status())
        if self.path == '/api/capital-adaptive':
            try:
                return self.send(capital_adaptive_diagnostic())
            except (OSError, KeyError, ValueError, TypeError, json.JSONDecodeError):
                return self.send({'error': 'CN99 资本自适应回放缺失或指纹不一致，请先运行 python3 -m research.capital_adaptive_replay'}, code=409)
        match = re.fullmatch(r'/api/capital-adaptive/curve/(.+)', self.path)
        if match:
            try:
                return self.send(capital_adaptive_diagnostic(unquote(match[1])))
            except (OSError, KeyError, ValueError, TypeError, json.JSONDecodeError):
                return self.send({'error': 'CN99 曲线不存在或回放指纹不一致。'}, code=404)
        match = re.fullmatch(r'/api/cn76-attribution/(10000|100000|1000000)/(base|stress|delay)', self.path)
        if match:
            try:
                return self.send(attribution.diagnostic(int(match[1]), match[2]))
            except (OSError, KeyError, ValueError, TypeError):
                return self.send({'error': 'CN76 资产归因不可用，请确认净值缓存完整且未失效。'}, code=409)
        if self.path == '/api/identity':
            try:
                return self.send(json.loads((ROOT/'identity'/'identity_report.json').read_bytes()))
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                return self.send({'error': '身份层尚未生成，请运行 python3 -m research.instrument_identity'}, code=409)
        if self.path == '/api/identity-gate':
            try:
                return self.send(json.loads((ROOT/'identity_gate'/'identity_gate.json').read_bytes()))
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                return self.send({'error': '身份数据门尚未生成，请运行 python3 -m research.identity_gate'}, code=409)
        if self.path == '/api/identity-evidence-matrix':
            try:
                summary = json.loads((ROOT/'identity_evidence_matrix'/'summary.json').read_bytes())
                rows = pd.read_csv(ROOT/'identity_evidence_matrix'/'identity_evidence_matrix.csv').to_dict('records')
                return self.send(dict(summary=summary, rows=rows, read_only=True))
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                return self.send({'error': '身份逐项证据矩阵尚未生成，请运行 python3 -m research.identity_evidence_matrix'}, code=409)
        if self.path == '/api/route-b-corporate-action-matrix':
            try:
                summary = json.loads((ROOT/'route_b_corporate_action_matrix'/'summary.json').read_bytes())
                matrix = pd.read_csv(ROOT/'route_b_corporate_action_matrix'/'large_event_matrix.csv').to_dict('records')
                chain = json.loads((ROOT/'route_b_corporate_action_matrix'/'affected_event_chain.json').read_bytes())
                return self.send(dict(summary=summary, matrix=matrix, chain=chain, read_only=True))
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                return self.send({'error': 'CN43/CN44 公司行为矩阵尚未生成，请运行 python3 -m research.route_b_corporate_action_matrix'}, code=409)
        if self.path == '/api/candidate-observation':
            try:
                return self.send(json.loads((ROOT/'candidate_observation.json').read_bytes()))
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                return self.send({'error': '候选前瞻快照尚未生成，请运行 python3 -m research.candidate_observation'}, code=409)
        if self.path == '/api/candidate-execution':
            return self.send(candidate_execution.latest())
        if self.path == '/api/route-a-status':
            return self.send(route_a_status())
        if self.path == '/api/candidate-attribution':
            try:
                return self.send(candidate_attribution.read())
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                return self.send({'error': '候选策略归因尚未生成，请运行 python3 -m research.candidate_attribution'}, code=409)
        if self.path == '/api/route-b-official-extract':
            try:
                rows = json.loads((route_b_official_extract.DEFAULT_OUTPUT / 'extracted.json').read_bytes())
                summary = json.loads((route_b_official_extract.DEFAULT_OUTPUT / 'summary.json').read_bytes())
                return self.send(dict(status='ready', rows=rows,
                                      manual_review_required=summary.get('manual_review_required', len(rows)),
                                      decision=summary.get('decision', 'evidence extraction only')))
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                return self.send({'error': 'Route B 公告正文提取尚未生成，请运行 python3 -m research.route_b_official_extract'}, code=409)
        if self.path == '/api/route-b-visibility':
            return self.send(self.server.route_b_visibility)
        if self.path == '/api/route-b-source-audit':
            return self.send(self.server.route_b_source_audit)
        if self.path == '/api/route-b-ftshare-coverage':
            return self.send(self.server.route_b_ftshare_coverage)
        if self.path == '/api/route-b-free-sources':
            return self.send(self.server.route_b_free_sources)
        if self.path == '/api/route-b-gate':
            return self.send(self.server.route_b_gate)
        if self.path == '/api/health':
            return self.send({**self.server.health, 'control_plane': control_plane_status(self.server)})
        if self.path == '/api/factor-input-audit':
            return self.send(self.server.factor_input_audit)
        if self.path == '/api/organization':
            return self.send(self.server.organization)
        if self.path == '/api/research-runs':
            return self.send(self.server.research_runs)
        if self.path == '/api/experiment-plan':
            return self.send(self.server.experiment_plan)
        if self.path == '/api/roadmap':
            return self.send(self.server.roadmap)
        if self.path == '/api/cn92':
            return self.send(self.server.cn92)
        if self.path == '/api/state':
            return self.send(_state_response(self.server))
        if self.path == '/api/catalog':
            return self.send(self.server.strategy_catalog)
        if self.path == '/api/data':
            return self.send(catalog.inspect())
        if self.path == '/api/snapshots':
            return self.send({'snapshots': self.server.snapshots, 'read_only': True})
        if self.path == '/api/sources':
            return self.send(sources.inspect())
        if self.path == '/api/budget-sensitivity':
            try:
                return self.send(pool_budget.archived_sensitivity())
            except (OSError, ValueError):
                return self.send({'error': '缺少原始 CN51 月度明细或指纹不符。'}, code=409)
        if self.path == '/api/etf-capital':
            try:
                summary = pd.read_csv(ROOT/'etf_capital.csv').to_dict('records')
                report = json.loads((ROOT/'etf_capital.json').read_bytes())
                return self.send({'summary': summary, 'snapshot': report.get('snapshot'),
                                  'decision': report.get('decision')})
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                return self.send({'error': '缺少 ETF 资金适配诊断，请运行 python3 -m research.etf_capital'}, code=409)
        if self.path == '/api/etf-candidate':
            try:
                return self.send(candidate_etf_diagnostic())
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                return self.send({'error': '缺少 CN74 候选诊断或 CSV 指纹不一致，请运行 python3 -m research.etf_candidate_backtest'}, code=409)
        if self.path == '/api/cn76-holdout':
            try:
                return self.send(cn76_holdout.diagnostic())
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                return self.send({'error': '缺少 CN76 holdout 审计，请运行 python3 -m research.cn76_holdout'}, code=409)
        if self.path == '/api/paper-targets':
            try:
                return self.send(paper_targets())
            except (OSError, ImportError, KeyError, ValueError, TypeError):
                return self.send({'error': '冻结快照纸面目标不可用，请检查 research.paper_etf 输入。'}, code=409)
        if self.path == '/api/paper-index-targets':
            try:
                return self.send(paper_index_targets())
            except (OSError, ImportError, KeyError, ValueError, TypeError):
                return self.send({'error': '冻结快照宽基指数纸面目标不可用，请检查 research.paper_index 输入。'}, code=409)
        if self.path == '/api/paper-account':
            try:
                return self.send(paper_account.summary())
            except (OSError, KeyError, ValueError, TypeError, json.JSONDecodeError):
                return self.send({'error': '本机纸面账户账本不可用，请检查 paper_account.jsonl。'}, code=409)
        if self.path == '/api/forward-status':
            try:
                return self.send(forward_status.status_payload())
            except (OSError, KeyError, ValueError, TypeError):
                return self.send({'error': '前瞻档案不可用，请运行 python3 -m research.forward status。'}, code=409)
        if self.path == '/api/forward-preflight':
            try:
                return self.send(forward_preflight.guarded_check())
            except (OSError, KeyError, ValueError, TypeError):
                return self.send({'error': 'CN14 preflight 不可用，请检查 FTShare 交易日历。'}, code=409)
        if self.path == '/api/forward-cn83-preflight':
            try:
                return self.send(forward_cn83_preflight.guarded_check())
            except (OSError, KeyError, ValueError, TypeError):
                return self.send({'error': 'CN83 preflight 不可用，请检查 FTShare 交易日历。'}, code=409)
        if self.path == '/api/exposure-audit':
            try:
                table = exposure_audit.build()
                rows = json.loads(table.to_json(orient='records'))
                return self.send({
                    'diagnostic_only': True,
                    'protocol': '前一日实际暴露 × 同一可执行基准账户；现金收益按零处理',
                    'rows': rows,
                    'note': '匹配路径仅用于归因，不是可交易净值；不使用当日暴露解释当日收益。',
                })
            except (OSError, KeyError, ValueError, TypeError):
                return self.send({'error': '暴露拆解不可用，请运行 python3 -m research.exposure_audit。'}, code=409)
        if self.path in self.server.docs:
            return self.send(self.server.docs[self.path].read_bytes(), 'text/plain')
        check = re.fullmatch(r'/checks/([a-z0-9_]+)\.(json|csv)', self.path)
        if check and (check[1] == 'seats' or check[1] in REPLAYS):
            name, suffix = check.groups()
            report, detail = ROOT/f'{name}.json', ROOT/f'{name}.csv'
            if not report.is_file() or not detail.is_file():
                module = 'index_volume' if name == index_volume.ARCHIVE_NAME else name
                return self.send({'error': f'本机缺少审计结果，请先运行 python3 -m research.{module}'}, code=404)
            try:
                data = json.loads(report.read_bytes())
                if digest(detail) != data['csv_sha256']:
                    raise ValueError('CSV changed')
            except (ValueError, KeyError, TypeError):
                return self.send({'error': '审计文件不完整或明细指纹不一致，请重新生成。'}, code=409)
            if suffix == 'csv':
                return self.send(detail.read_bytes(), 'text/csv')
            return self.send(data)
        match = re.fullmatch(r'/runs/([a-f0-9]{32})\.(json|csv|cash\.csv|events\.csv|manifest\.json)', self.path)
        if match:
            key, suffix = match.groups()
            filenames = {'json': 'result.json', 'csv': 'trades.csv', 'cash.csv': 'cash.csv',
                         'events.csv': 'events.csv', 'manifest.json': 'manifest.json'}
            path = STORE/'runs'/key/filenames[suffix]
            if suffix in ('json', 'csv', 'cash.csv') and not path.exists():
                path = STORE/f'{key}.{suffix}'
            meta = STORE/f'job-{key}.json'
            if meta.exists():
                job = json.loads(meta.read_text())
                expected = job.get({'json':'result_hash', 'csv':'trades_hash', 'cash.csv':'cash_hash',
                                    'events.csv':'events_hash', 'manifest.json':'manifest_hash'}[suffix])
                allowed = job['status'] == 'done' or (suffix == 'manifest.json' and job['status'] == 'failed')
                if suffix == 'events.csv' and job.get('schema_version', 0) < 2:
                    return self.send({'error': '旧版事件账本未通过核对，请复制配置复跑'}, code=409)
                if allowed and path.is_file() and digest(path) == expected:
                    kind = 'application/json' if suffix in ('json', 'manifest.json') else 'text/csv'
                    return self.send(path.read_bytes(), kind)
                return self.send({'error': '结果未完成或指纹不一致'}, code=409)
        name = self.path.removeprefix('/archive/')
        if self.path.startswith('/archive/') and name in ARCHIVE and (ROOT/name).is_file():
            kind = {'.html':'text/html', '.json':'application/json', '.csv':'text/csv'}
            return self.send((ROOT/name).read_bytes(), kind[Path(name).suffix])
        self.send_error(404)

    def do_POST(self):
        if (self.headers.get('Host') not in ALLOWED_HOSTS or self.headers.get('Origin') not in ALLOWED_ORIGINS
                or self.headers.get_content_type() != 'application/json'):
            return self.send_error(403)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 8192:
                raise ValueError('请求长度不正确')
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError('需要 JSON 对象')
            if self.path in {'/api/run', '/api/reproduce'} and control_plane_status(self.server)['stale']:
                return self.send({'error': '控制面已变化，请重启工作台后再运行实验。'}, code=409)
            if self.path == '/api/reproduce':
                try:
                    result = reproduce(payload.get('name'))
                except (OSError, AssertionError, KeyError, ArithmeticError, RuntimeError, ValueError, TypeError):
                    return self.send({'error': '复算失败，请检查冻结输入、已生成的文件和时序校验。'}, code=409)
                return self.send(result)
            if self.path == '/api/run':
                return self.send(submit(payload), code=202)
            if self.path == '/api/note':
                parent = payload.get('parent')
                parents = ['branch:'+branch['id'] for branch in self.server.branches]
                if parent not in parents+[node['id'] for node in self.server.routes]+[job['id'] for job in records('job')]:
                    raise ValueError('未找到关联记录')
                note = dict(id=uuid4().hex, created=stamp(), parent=parent, body=text(payload.get('body'), 1200))
                if 'need' in payload:
                    branch = next((item for item in self.server.branches if 'branch:'+item['id'] == parent), None)
                    if not branch or payload['need'] not in branch['needs']:
                        raise ValueError('补证项与当前分支不匹配，请刷新后重试')
                    note['need'] = payload['need']
                save(STORE/f"note-{note['id']}.json", note)
                return self.send(note, code=201)
            self.send_error(404)
        except (ValueError, RecursionError) as error:
            self.send({'error': str(error)}, code=400)


def main(argv=None):
    global SERVER_ROUTES, SERVER_BRANCHES, SERVER_EXPERIMENTS, REGISTRY_HASH
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1', choices=('127.0.0.1', 'localhost'))
    parser.add_argument('--port', type=int, default=8876)
    args = parser.parse_args(argv)
    hosts = {f'{args.host}:{args.port}', f'localhost:{args.port}'}
    ALLOWED_HOSTS.update(hosts)
    ALLOWED_ORIGINS.update('http://' + host for host in hosts)
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        server.routes = json.loads((HERE/'routes.json').read_text())
        server.branches = json.loads((HERE/'branches.json').read_text())
        SERVER_ROUTES, SERVER_BRANCHES = server.routes, server.branches
        validate_branches(server.branches, server.routes)
        experiment_registry.check(routes=server.routes, branches=server.branches)
        server.experiments = experiment_registry.load()['experiments']
        SERVER_EXPERIMENTS = server.experiments
        REGISTRY_HASH = digest(HERE/'experiments.json')
        server.strategy_catalog = strategy_catalog.load()
        errors = strategy_catalog.validate(server.strategy_catalog, server.branches)
        if errors:
            raise ValueError("\n".join(errors))
        server.program = program.load()
        errors = program.validate(server.program)
        if errors:
            raise ValueError("\n".join(errors))
        server.organization = organization.audit(HERE)
        server.research_runs = research_runs()
        try:
            server.experiment_plan = experiment_runner.plan()
        except experiment_runner.RunnerError as error:
            server.experiment_plan = {
                'version': 'experiment-runner-plan-v1',
                'read_only': True,
                'ready': 0,
                'blocked': len(server.experiments),
                'experiments': [],
                'error': str(error),
            }
        server.roadmap = roadmap.load(HERE)
        server.control_plane_hash = control_plane_fingerprint()
        server.control_plane_loaded_at = stamp()
        server.data_health = catalog.inspect()
        server.source_health = sources.inspect()
        try:
            server.identity = json.loads((ROOT/'identity'/'identity_report.json').read_bytes())
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            server.identity = {'status': 'missing', 'decision': '身份层尚未生成'}
        try:
            server.identity_gate = json.loads((ROOT/'identity_gate'/'identity_gate.json').read_bytes())
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            server.identity_gate = {'status': 'missing', 'decision': '身份数据门尚未生成'}
        try:
            server.identity_evidence_matrix = json.loads(
                (ROOT/'identity_evidence_matrix'/'summary.json').read_bytes()
            )
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            server.identity_evidence_matrix = {
                'status': 'missing',
                'decision': '身份逐项证据矩阵尚未生成',
            }
        try:
            server.route_b_corporate_action_matrix = json.loads(
                (ROOT/'route_b_corporate_action_matrix'/'summary.json').read_bytes()
            )
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            server.route_b_corporate_action_matrix = {
                'status': 'missing',
                'decision': 'CN43/CN44 公司行为矩阵尚未生成',
            }
        try:
            server.route_b_rights_evidence = json.loads(
                (ROOT/'route_b_rights_evidence'/'summary.json').read_bytes()
            )
            server.route_b_rights_evidence['status'] = 'blocked'
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            server.route_b_rights_evidence = {
                'status': 'missing',
                'decision': 'Route B 权益证据尚未生成',
            }
        try:
            server.route_b_official_extract = {
                'status': 'ready',
                'rows': json.loads((route_b_official_extract.DEFAULT_OUTPUT / 'extracted.json').read_bytes()),
            }
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            server.route_b_official_extract = {
                'status': 'missing',
                'rows': [],
                'decision': 'Route B 公告正文提取尚未生成',
            }
        try:
            server.route_b_visibility = json.loads((ROOT/'route_b_visibility'/'summary.json').read_bytes())
            server.route_b_visibility['status'] = 'ready'
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            server.route_b_visibility = {
                'status': 'missing',
                'decision': 'Route B Internet Archive 可见性补充尚未生成',
            }
        try:
            server.route_b_source_audit = json.loads(
                (ROOT/'route_b_source_audit'/'summary.json').read_bytes()
            )
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            server.route_b_source_audit = {
                'status': 'missing',
                'decision': '本机 FTShare Route B 数据源审计尚未生成',
            }
        try:
            server.route_b_ftshare_coverage = json.loads(
                (ROOT/'route_b_ftshare_coverage'/'summary.json').read_bytes()
            )
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            server.route_b_ftshare_coverage = {
                'status': 'missing',
                'decision': 'FTShare 固定身份覆盖探针尚未生成',
            }
        server.route_b_free_sources = free_source_audit.audit()
        server.route_b_gate = route_b_gate.evaluate()
        server.health = health.audit()
        server.snapshots = paper_snapshot.inventory()
        try:
            server.factor_input_audit = json.loads(
                (factor_input_audit.OUTPUT / 'summary.json').read_bytes()
            )
            server.factor_input_audit['status'] = 'ready'
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            server.factor_input_audit = {
                'status': 'missing',
                'decision': '股票因子输入审计尚未生成，请运行 python3 -m research.factor_input_audit',
            }
        try:
            server.cn92 = json.loads((ROOT/'cn92'/'CN92.json').read_bytes())
            server.cn92['status'] = 'ready'
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            server.cn92 = {
                'status': 'missing',
                'decision': 'CN92 年度依赖检验尚未生成',
            }
        try:
            server.candidate_observation = json.loads((ROOT/'candidate_observation.json').read_bytes())
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            server.candidate_observation = {'status': 'missing', 'note': '候选前瞻快照尚未生成'}
        server.performance_coverage = performance.coverage(server.experiments)
        server.route_a_status = route_a_status()
        server.paper_account = paper_account.summary()
        server.jobs, server.notes = records('job'), records('note')
        reviews = sorted(HERE.glob('REVIEW_*.md'))
        if not reviews:
            raise ValueError('No review document found')
        server.docs = {'/protocol': HERE/'PROTOCOL.md', '/learning': HERE/'CN22-plan.md',
                       '/architecture': HERE/'ARCHITECTURE.md',
                       '/platform-comparison': HERE/'PLATFORM_COMPARISON.md',
                       '/roadmap-ab': HERE/'ROADMAP_AB.md',
                       '/identity-sample-audit': HERE/'IDENTITY_SAMPLE_AUDIT.md',
                       '/identity-gate': HERE/'IDENTITY_GATE.md',
                       '/identity-evidence-matrix': HERE/'IDENTITY_EVIDENCE_MATRIX.md',
                       '/route-b-corporate-action-matrix': HERE/'ROUTE_B_CORPORATE_ACTION_MATRIX.md',
                       '/route-b-ftshare-coverage': HERE/'CN107.md',
                       '/external-components': HERE/'EXTERNAL_COMPONENTS.md',
                       '/registry': HERE/'experiments.json', '/catalog': HERE/'strategy_catalog.json',
                       '/framework': HERE/'FRAMEWORK.md', '/cash': HERE/'CN23-plan.md',
                       '/cn92': HERE/'CN92.md',
                       '/research-playbook': HERE/'RESEARCH_PLAYBOOK.md',
                       '/workbench': HERE/'WORKBENCH.md',
                       '/route-a-selection': HERE/'ROUTE_A_SELECTION.md',
                       '/review/latest': reviews[-1],
                       '/program': HERE/'PROGRAM.md',
                       '/roadmap': HERE/'ROADMAP.md',
                       '/external-sources': HERE/'EXTERNAL_SOURCES.md',
                       '/plans/CN51-sensitivity': HERE/'CN51-sensitivity-plan.md',
                       '/paper-etf': HERE/'PAPER_ETF.md', '/paper-index': HERE/'PAPER_INDEX.md',
                       '/index-events': HERE/'INDEX_EVENTS.md', '/docs/FACTOR_DATA': HERE/'FACTOR_DATA.md',
                       '/docs/CN101-factor-input-audit': HERE/'CN101-factor-input-audit.md',
                       '/docs/CN102-price-factor-causality': HERE/'CN102-price-factor-causality.md',
                       '/docs/strategy-results': HERE/'STRATEGY_RESULTS.md'}
        for node in server.routes:
            source = (HERE.parent/node['source']).resolve()
            if not source.is_relative_to(HERE.parent) or source.suffix != '.md' or not source.is_file():
                raise ValueError(node['source'])
            server.docs['/docs/'+node['id']] = source
            plan = HERE / (node['id'] + '-plan.md')
            if plan.is_file() and plan.resolve().parent == HERE:
                server.docs['/plans/'+node['id']] = plan
        STORE.mkdir(parents=True, exist_ok=True)
        for job in records('job'):
            if job['status'] in ('queued','running'):
                if job.get('schema_version') == provenance.SCHEMA_VERSION:
                    finish(job, '服务中断，未采纳；请重新发起')
                    continue
                job.update(status='failed', progress='服务中断，未采纳；请重新发起', finished=stamp())
                save(STORE/f"job-{job['id']}.json", job)
        server.jobs, server.notes = records('job'), records('note')
        server.state_payload = _state_payload(server)
        server.state_response_key = None
        server.state_response_body = b''
        print(f'http://{args.host}:{args.port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
