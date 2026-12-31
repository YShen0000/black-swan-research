"""Offline daily account replays for the studio. No interpolation of summary statistics."""
import argparse
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd

from . import (cn61, cn65, cn68, cn75, cn76, cn77, cn78, cn79, cn80, cn81, cn82, cn83, cn84, etf_frequency, etf_pools, index_support, index_track,
               index_volume, lab, pool_backtest as pool)
from .execution import simulate
from .forward import checksum
from .freeze import ROOT, digest
from .run import POSITION_FIELDS, metrics, reconcile


STORE = ROOT/'studio'/'performance'
HERE = Path(__file__).resolve().parent
ARCHIVES = ('pool_cash', 'etf_timing', 'pool_backtest', 'etf_frequency', 'index_track',
            'index_support', index_volume.ARCHIVE_NAME, 'cn68')
SCENARIOS = {settings: key for key, settings in lab.SCENARIOS.items()}
STRATEGIES = {
    'CN46:P3': ('逐月池 · 双月确认退出', '观察'),
    'CN46:P0': ('逐月池 · 波动预算轮动', '对照'),
    'CN46:S75': ('逐月池 · 股票恒定七五折', '对照'),
    'CN64:VP': ('宽基放量共振 v3', '探索'),
    'CN60:T': ('沪深 300 · 200 日趋势', '对照'),
    'CN60:CT': ('半仓底仓 + 日线机动', '否决'),
    'CN62:S': ('回撤触发底仓 + 日线机动', '否决'),
    'CN68:POOL20_EW': ('成交额前 20 等权', '对照'),
    'CN68:MOM20': ('动量选股', '否决'),
    'CN68:LOW_RV20': ('低波动选股', '否决'),
    'CN68:LOW_DOWN20': ('低下行风险选股', '否决'),
    'CN68:COMPOSITE20': ('合成因子 20 席', '否决'),
    'CN68:TREND_COMPOSITE20': ('合成因子 + 市场趋势', '否决'),
    'CN21:V': ('六 ETF · 波动预算轮动', '对照'),
    'CN21:EQ6': ('六 ETF · 等权', '对照'),
    'CN21:DS': ('下行风险均衡', '否决'),
    'CN21:BR': ('收盘突破', '否决'),
    'CN21:RV': ('趋势内反转', '否决'),
    'CN21:ML': ('滚动岭回归', '否决'),
    'CN21:MIX': ('下行风险 + 岭回归各半', '否决'),
    'CN22:FIX': ('固定三因子打分', '对照'),
    'CN22:MLC': ('岭回归 · 黄金留现', '对照'),
    'CN22:FIXC': ('固定打分 · 黄金留现', '对照'),
    'CN38:P0': ('固定池 · 波动预算轮动', '旧对照'),
    'CN38:P1': ('固定池 · 单月退出', '旧对照'),
    'CN38:P3': ('固定池 · 双月确认退出', '旧对照'),
    'CN63:P0_quarterly': ('固定池 · P0 季调', '否决'),
    'CN63:P3_quarterly': ('固定池 · P3 季调', '否决'),
    'CN63:P0_semiannual': ('固定池 · P0 半年调', '否决'),
    'CN63:P3_semiannual': ('固定池 · P3 半年调', '否决'),
    'CN75:R1': ('固定三 ETF · 50/25/25 防御基线', '候选'),
    'CN76:EQ25': ('风险预算 · 25% 股票', '候选'),
    'CN76:EQ50': ('风险预算 · 50% 股票', '对照'),
    'CN76:EQ75': ('风险预算 · 75% 股票', '候选'),
    'CN76:GATE50': ('趋势门控 · 50% 股票', '探索'),
    'CN77:RP': ('逆波动风险平价 · 三 ETF', '探索'),
    'CN77:FIXED': ('逆波动实验 · 固定 50/25/25 对照', '对照'),
    'CN77:BUYHOLD': ('逆波动实验 · 510300 买入持有对照', '对照'),
    'CN78:RB25': ('股票风险预算 · 25%', '探索'),
    'CN78:RB50': ('股票风险预算 · 50%', '探索'),
    'CN78:RB75': ('股票风险预算 · 75%', '探索'),
    'CN79:ABS10': ('ETF 绝对趋势 · 10个月', '探索'),
    'CN79:REL12_TOP2': ('ETF 相对强弱 · 前二', '探索'),
    'CN79:FIXED': ('ETF 状态实验 · 固定对照', '对照'),
    'CN80:DUAL6': ('ETF 双重广度门 · 前三', '探索'),
    'CN80:EQ6_CONTROL': ('ETF 六只等权 · 控制', '对照'),
    'CN81:MARKET_BRAKE': ('ETF 市场级刹车', '探索'),
    'CN81:EQ6_CONTROL': ('ETF 六只等权 · 控制', '对照'),
    'CN82:VOL12_60': ('ETF 无杠杆波动预算', '候选'),
    'CN82:EQ6_CONTROL': ('ETF 六只等权 · 控制', '对照'),
    'CN83:MOM3_VOL12': ('动量前三 · 无杠杆波动预算', '候选'),
    'CN83:CN82_CONTROL': ('CN82 波动预算 · 控制', '对照'),
    'CN84:MIX50': ('CN82/CN83 · 固定 50/50 子策略融合', '探索'),
}

RESULT_SCHEMA_VERSION = 1
_SOURCE_SIGNATURE = None
_SOURCE_HASHES = None
_READ_CACHE = {}
_RESULT_CACHE = {}


def _status_manifest_path():
    return STORE/'status.json'


def _cache_paths():
    return [
        (capital, scenario, STORE/f'{capital}-{scenario}.json')
        for capital in lab.CAPITALS
        for scenario in SCENARIOS.values()
    ]


def _write_status_manifest(source_hashes):
    files = []
    for capital, scenario, path in _cache_paths():
        stat = path.stat()
        files.append({
            'capital': capital,
            'scenario': scenario,
            'file': path.name,
            'inode': stat.st_ino,
            'modified_ns': stat.st_mtime_ns,
            'size': stat.st_size,
        })
    payload = {
        'schema_version': RESULT_SCHEMA_VERSION,
        'sources': source_hashes,
        'files': files,
    }
    path = _status_manifest_path()
    with NamedTemporaryFile('w', dir=STORE, delete=False) as stream:
        json.dump(payload, stream, sort_keys=True, separators=(',', ':'))
    Path(stream.name).replace(path)


def _read_status_manifest(source_hashes):
    path = _status_manifest_path()
    try:
        manifest = json.loads(path.read_bytes())
        if (manifest.get('schema_version') != RESULT_SCHEMA_VERSION
                or manifest.get('sources') != source_hashes):
            return None
        expected = {(item['capital'], item['scenario']): item for item in manifest['files']}
        if set(expected) != {(capital, scenario) for capital, scenario, _ in _cache_paths()}:
            return None
        for capital, scenario, cache_path in _cache_paths():
            item = expected[capital, scenario]
            stat = cache_path.stat()
            if (item.get('file') != cache_path.name
                    or item.get('inode') != stat.st_ino
                    or item.get('modified_ns') != stat.st_mtime_ns
                    or item.get('size') != stat.st_size):
                return None
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None
    return manifest


def coverage(registry):
    """Describe which registered experiments have validated performance curves."""
    if isinstance(registry, dict):
        registry = registry.get('experiments', [])
    if not isinstance(registry, list):
        raise TypeError('registry must be a list or an experiments object')

    declared = {}
    explicit = {item['id']: item['performance_keys'] for item in registry
                if item.get('performance_keys') is not None}
    for identifier, keys in explicit.items():
        declared[identifier] = list(keys)
    for key in STRATEGIES:
        identifier = key.split(':', 1)[0]
        if identifier not in explicit:
            declared.setdefault(identifier, []).append(key)
    for keys in declared.values():
        keys.sort()

    payloads = []
    for capital in lab.CAPITALS:
        for scenario in SCENARIOS.values():
            try:
                payloads.append(read(capital, scenario))
            except (OSError, KeyError, ValueError, TypeError):
                payloads = []
                break
        if not payloads:
            break

    available = {}
    if payloads:
        for identifier, keys in declared.items():
            available[identifier] = [
                (key, payloads[0]['accounts'][key].get('benchmark'))
                for key in keys
                if all(key in payload.get('accounts', {})
                       and payload['accounts'][key].get('benchmark') in payload.get('accounts', {})
                       for payload in payloads)
            ]

    reasons = {
        'blocked': '实验受阻，尚未生成可回放净值',
        'rejected': '实验已否决，未纳入可回放净值',
        'forward_locked': '实验已锁定，但尚未生成可回放净值',
        'exploration': '实验仍在探索，尚未生成可回放净值',
    }
    rows = []
    registered = set()
    for item in registry:
        identifier = item.get('id')
        registered.add(identifier)
        keys = declared.get(identifier, [])
        matches = available.get(identifier, [])
        curve_keys = [key for key, _ in matches]
        benchmark_keys = sorted({benchmark for _, benchmark in matches})
        expected_benchmark = item.get('benchmark')
        benchmark_mismatch = bool(expected_benchmark and benchmark_keys and
                                  set(benchmark_keys) != {expected_benchmark})
        if keys and len(curve_keys) == len(keys) and not benchmark_mismatch:
            reason = '逐日净值已生成，benchmark 已绑定并通过校验'
            curve_available = True
        elif benchmark_mismatch:
            reason = f'登记 benchmark 与净值绑定不一致：{expected_benchmark} / {"、".join(benchmark_keys)}'
            curve_available = False
        elif keys and curve_keys:
            reason = '仅部分性能曲线可用，需补齐其余曲线'
            curve_available = False
        elif keys:
            reason = '已登记性能键，但净值文件缺失或校验不通过'
            curve_available = False
        else:
            reason = reasons.get(item.get('status'), '已登记，但尚未接入逐日净值回放')
            curve_available = False
        rows.append({
            'id': identifier,
            'status': item.get('status'),
            'curve_available': curve_available,
            'performance_keys': keys,
            'benchmark_keys': benchmark_keys,
            'reason': reason,
        })
    for identifier in sorted(set(declared) - registered):
        matches = available.get(identifier, [])
        rows.append({
            'id': identifier,
            'status': 'legacy_unregistered',
            'curve_available': bool(matches) and len(matches) == len(declared[identifier]),
            'performance_keys': declared[identifier],
            'benchmark_keys': sorted({benchmark for _, benchmark in matches}),
            'reason': '已有逐日净值，但尚未登记到 experiments.json',
        })
    return rows


def result_contract(capital, scenario):
    """Return one normalized, auditable record for every replayed strategy.

    The existing performance payload is kept as the storage format for backward
    compatibility. This contract is the stable boundary used by the workbench:
    strategy metadata, its bound benchmark, fee-after metrics, and aligned daily
    series are returned together so a caller cannot silently compare different
    start dates or unrelated benchmarks.
    """
    registry_path = HERE/'experiments.json'
    payload = read(capital, scenario)
    result_path = STORE/f'{capital}-{scenario}.json'
    result_stat = result_path.stat()
    registry_hash = digest(registry_path) if registry_path.is_file() else None
    cache_key = (
        capital, scenario, result_stat.st_ino, result_stat.st_mtime_ns, result_stat.st_size,
        registry_hash, tuple(sorted(payload.get('sources', {}).items())),
    )
    cached = _RESULT_CACHE.get(cache_key)
    if cached is not None:
        return cached
    days = list(payload['days'])
    registry = {}
    if registry_path.is_file():
        registry = {
            item['id']: item for item in
            json.loads(registry_path.read_text(encoding='utf8')).get('experiments', [])
        }
    records = []
    benchmark_keys = set()
    for key, metadata in payload.get('strategies', {}).items():
        if key not in payload['accounts']:
            raise ValueError(f'策略缺少账户曲线：{key}')
        account = payload['accounts'][key]
        benchmark_key = account.get('benchmark')
        if benchmark_key not in payload['accounts']:
            raise ValueError(f'{key} 缺少 benchmark 曲线：{benchmark_key}')
        benchmark = payload['accounts'][benchmark_key]
        start = account.get('start')
        benchmark_start = benchmark.get('start')
        if start != benchmark_start:
            raise ValueError(f'{key} 与 benchmark 起点不一致：{start} / {benchmark_start}')
        try:
            start_index = days.index(start)
        except ValueError as error:
            raise ValueError(f'{key} 起点不在交易日序列中：{start}') from error
        nav = list(account.get('nav', []))
        benchmark_nav = list(benchmark.get('nav', []))
        if len(nav) != len(benchmark_nav) or len(nav) != len(days) - start_index:
            raise ValueError(f'{key} 与 benchmark 或交易日序列长度不一致')
        benchmark_keys.add(benchmark_key)
        experiment = registry.get(key.split(':', 1)[0])
        registry_record = None
        if experiment:
            registry_record = {
                field: experiment.get(field) for field in (
                    'branch', 'plan_file', 'result_file', 'data_snapshot',
                    'evaluation_window', 'primary_baseline', 'decision', 'next_action',
                )
            }
        records.append({
            'key': key,
            'id': key.split(':', 1)[0],
            'name': metadata[0],
            'status': metadata[1],
            'benchmark': benchmark_key,
            'registry': registry_record,
            'start': start,
            'end': days[-1],
            'metrics': {
                'cagr': account['cagr'],
                'max_drawdown': account['dd'],
                'average_exposure': account['exposure'],
                'final_nav': nav[-1],
                'benchmark_final_nav': benchmark_nav[-1],
                'relative_final_nav': nav[-1] - benchmark_nav[-1],
            },
            'series': {
                'days': days[start_index:],
                'nav': nav,
                'benchmark_nav': benchmark_nav,
            },
        })
    result = {
        'schema_version': RESULT_SCHEMA_VERSION,
        'contract': 'strategy-results-v1',
        'capital': capital,
        'scenario': scenario,
        'days': days,
        'benchmark_keys': sorted(benchmark_keys),
        'records': records,
        'sources': payload['sources'],
        'read_only': True,
        'future_returns_recorded': False,
        'broker_order_submitted': False,
    }
    _RESULT_CACHE[cache_key] = result
    return result


def sources():
    files = [ROOT/f'{name}.{suffix}' for name in ARCHIVES for suffix in ('json', 'csv')]
    files.extend(Path(__file__).with_name(name+'.py') for name in (
        'performance', 'lab', 'execution', 'pool_backtest', 'etf_frequency', 'etf_pools', 'index_track',
        'index_support', 'index_volume', 'cn61', 'cn65', 'cn68', 'cn75', 'cn76', 'cn77', 'cn78', 'cn79', 'cn80', 'cn81', 'cn82', 'cn83', 'cn84', 'price_factor_backtest', 'stock_universe',
        'price_factor_audit', 'stock_panel', 'model', 'run', 'forward', 'freeze', 'validation', 'state_rules'))
    signature = tuple((str(path), path.stat().st_mtime_ns, path.stat().st_size) for path in files)
    global _SOURCE_SIGNATURE, _SOURCE_HASHES
    if signature != _SOURCE_SIGNATURE:
        _SOURCE_HASHES = {path.name: digest(path) for path in files}
        _SOURCE_SIGNATURE = signature
    return dict(_SOURCE_HASHES)


def cache_status():
    source_hashes = sources()
    manifest = _read_status_manifest(source_hashes)
    if manifest is not None:
        return {
            'root': str(STORE),
            'ready': True,
            'command': 'python3 -m research.performance',
            'files': [
                {
                    'capital': item['capital'],
                    'scenario': item['scenario'],
                    'file': item['file'],
                    'exists': True,
                    'valid': True,
                    'modified': item['modified_ns'] / 1_000_000_000,
                    'error': '',
                }
                for item in manifest['files']
            ],
        }
    rows = []
    for capital, scenario, path in _cache_paths():
        valid = False
        error = ''
        if path.is_file():
            try:
                read(capital, scenario)
                valid = True
            except (OSError, KeyError, ValueError, TypeError) as exc:
                error = str(exc)
        rows.append({'capital': capital, 'scenario': scenario, 'file': path.name,
                     'exists': path.is_file(), 'valid': valid,
                     'modified': path.stat().st_mtime if path.is_file() else None,
                     'error': error})
    return {'root': str(STORE), 'ready': bool(rows) and all(row['valid'] for row in rows),
            'command': 'python3 -m research.performance', 'files': rows}


def account(days, capital, daily, reference=None, holdings=None):
    if not daily.index.equals(pd.Index(days)) or not daily.index.is_monotonic_increasing or not daily.index.is_unique:
        raise ValueError('交易日缺失、重复或错位')
    wealth, cash = daily.wealth, daily.cash
    if (len(days) < 2 or wealth.iloc[0] != capital or not np.isfinite(daily[['wealth', 'cash']]).all().all()
            or wealth.min() <= 0 or cash.min() < -1e-7 or (cash - wealth).max() > 1e-7):
        raise ValueError('账户初值、净值或现金异常')
    years = (pd.Timestamp(days[-1]) - pd.Timestamp(days[0])).days / 365.25
    cagr, dd = metrics(wealth.pct_change(fill_method=None).iloc[1:], years)
    exposure = float((1 - cash / wealth).iloc[1:].mean())
    if reference is not None:
        if not np.allclose([cagr, dd, exposure], reference, atol=1e-8, rtol=0):
            raise ValueError(f'曲线与原年化、最大回撤或平均仓位不符：{reference}')
    result = dict(start=days[0], cagr=cagr, dd=dd, exposure=exposure,
                  nav=(wealth/capital).round(10).tolist(),
                  cash_nav=(daily.cash/capital).round(10).tolist(),
                  exposure_status='total_non_cash_only')
    if holdings is not None:
        from .state_rules import exposure_frame

        classified = exposure_frame(daily, holdings)
        result.update({key + '_exposure': float(value)
                       for key, value in classified.iloc[1:].mean().items()})
        result['exposure_series'] = {
            key: classified[key].round(10).tolist() for key in classified
        }
        result['exposure_status'] = 'classified'
    elif all(key in daily for key in ('stock_exposure', 'gold_exposure', 'bond_exposure', 'cash_exposure')):
        result.update({key: float(daily[key].iloc[1:].mean())
                       for key in ('stock_exposure', 'gold_exposure', 'bond_exposure', 'cash_exposure')})
        result['exposure_series'] = {
            key.removesuffix('_exposure'): daily[key].round(10).tolist()
            for key in ('stock_exposure', 'gold_exposure', 'bond_exposure', 'cash_exposure')
        }
        result['exposure_status'] = 'classified'
    return result


def references(hashes):
    checks = {}
    for name in ARCHIVES:
        report = json.loads((ROOT/f'{name}.json').read_bytes())
        if name != 'pool_backtest' and (report['csv_sha256'] != hashes[name+'.csv'] or
                not lab.SNAPSHOT.items() <= report['sources'].items()):
            raise ValueError(f'{name} 归档指纹不符')
        if name == 'pool_cash':
            continue
        if name == 'etf_timing':
            rows = pd.DataFrame(report['results']).query("clock == 'halt'")
        else:
            rows = pd.read_csv(ROOT/f'{name}.csv')
        for row in rows.to_dict('records'):
            key = row.get('key') or row.get('strategy') or row['method']
            scenario = row['scenario']
            if name == 'cn68':
                scenario = SCENARIOS[cn61.SCENARIOS[scenario]]
            identity = (name, row['capital'], scenario, key, row.get('frequency'))
            if identity in checks:
                raise ValueError(f'重复账户：{identity}')
            exposure = (1-row['cash_exposure'] if 'cash_exposure' in row
                        else row.get('mean_exposure', row.get('exposure')))
            checks[identity] = (row['cagr'], row.get('dd', row.get('max_dd', row.get('max_drawdown'))), exposure)
    return checks


def build(force=False):
    global _RESULT_CACHE
    hashes = sources()
    if not force and _read_status_manifest(hashes) is not None:
        print('性能缓存已是当前版本，跳过全量重放；如需强制重建请使用 --rebuild')
        return False
    _RESULT_CACHE = {}
    checks = references(hashes)
    calendar, panel, bars, flags, limits = lab.load()
    months = index_track.month_ends(calendar)
    start = months[0]
    dates = calendar[calendar.index(start):]
    books = {(capital, scenario): {} for capital in lab.CAPITALS for scenario in lab.SCENARIOS}
    bridge = pd.read_csv(ROOT/'pool_cash.csv', dtype={'day': str}, float_precision='round_trip')
    for (capital, scenario, key), rows in bridge.groupby(['capital', 'scenario', 'key']):
        opening = pd.DataFrame([dict(day=start, wealth=capital, cash=capital)])
        ledger = pd.concat([opening, rows[['day', 'wealth', 'cash']]]).set_index('day')
        books[capital, scenario]['CN46:'+key] = account(dates, capital, ledger,
            checks['etf_timing', capital, scenario, key, None])

    print('CN38 / 60 / 62 / 63 / 64 · ETF 与同期基准', flush=True)
    index_plans = index_support.plans(calendar, panel)
    wide = panel.loc[panel.index.get_level_values('symbol').isin(index_volume.BROAD_ETFS)]
    volume = index_volume.plan(wide, calendar)
    volume_start = calendar[index_volume.TREND_WINDOW-1]
    for capital, symbols in etf_pools.POOLS.items():
        base, rejected = pool.pool_plans(calendar, panel, symbols)
        if rejected or sorted(base) != months:
            raise ValueError('固定池日历或缺窗状态改变')
        states = pool.states(panel, calendar, months, symbols)
        fixed = {'P0': base, **{key: pool.overlay(base, states, key, rejected, symbols) for key in ('P1', 'P3')}}
        for scenario, (multiplier, delay) in lab.SCENARIOS.items():
            book = books[capital, scenario]

            def index_account(plan, first, reference=None):
                days = calendar[calendar.index(first):]
                book = []
                daily, _, _, gaps = simulate(capital, plan, days, bars, flags, multiplier, delay,
                                             limits=limits, position_log=book)
                if gaps:
                    raise ValueError('指数账户存在未解释权益')
                holdings = pd.DataFrame(book, columns=POSITION_FIELDS)
                return account(days, capital, daily, reference, holdings)

            for key, plan in index_plans.items():
                name, code = ('index_support', 'CN62') if key == 'S' else ('index_track', 'CN60')
                book[code+':'+key] = index_account(plan, start, checks[name, capital, scenario, key, None])
            book['CN64:VP'] = index_account(volume, volume_start,
                checks[index_volume.ARCHIVE_NAME, capital, scenario, 'volume_proxy', None])
            for first in (volume_start, months[1]):
                plan = {day: {index_track.INDEX: 1.} for day in [first, *months] if day >= first}
                book['B:'+first] = index_account(plan, first)
            for key, plan in fixed.items():
                daily, _, holdings = pool.account(capital, plan, dates, bars, flags, limits, scenario)
                book['CN38:'+key] = account(dates, capital, daily,
                    checks['pool_backtest', capital, scenario, key, None], holdings)
            for freq, every in etf_frequency.FREQUENCIES.items():
                if every == 1:
                    continue
                for key in ('P0', 'P3'):
                    plan = etf_frequency.sampled_plan(months, base, states, every, key, symbols)
                    daily, _, holdings = pool.account(capital, plan, dates, bars, flags, limits, scenario)
                    book[f'CN63:{key}_{freq}'] = account(dates, capital, daily,
                        checks['etf_frequency', capital, scenario, key, freq], holdings)

    print('CN21 / 22 · 六 ETF 实验室', flush=True)
    ledgers = []
    result, _ = lab.experiment(['DS', 'BR', 'RV', 'ML', 'FIX'], {'DS': 50, 'ML': 50},
                               progress=lambda message: None, ledger_log=ledgers,
                               account_log_only=True)
    for ledger, row in zip(ledgers, result['rows'], strict=True):
        key, capital, scenario = row['key'], row['capital'], row['scenario']
        code = 'CN22' if key in ('FIX', 'MLC', 'FIXC') else 'CN21'
        books[capital, scenario][code+':'+key] = account(dates, capital, ledger.set_index('day'),
            [row['cagr'], row['dd'], row['exposure']])

    print('CN68 · 更正股票池', flush=True)
    ledgers = []
    cn61.run(rights=cn65.ISSUES, inputs=lambda: cn68.load_execution_inputs(loader=cn68.corrected), ledger_log=ledgers)
    for ledger in ledgers:
        row = ledger.iloc[0]
        scenario = SCENARIOS[cn61.SCENARIOS[row.scenario]]
        books[row.capital, scenario]['CN68:'+row.key] = account(dates[dates.index(months[1]):], row.capital,
            ledger.set_index('day'), checks['cn68', row.capital, scenario, row.key, None])

    print('CN75 / CN76 · 资本适配与风险预算', flush=True)
    fixed_r1 = cn75.fixed_plan(calendar)
    budget_plans = cn76.plans(calendar, panel)
    new_plans = {'CN75:R1': fixed_r1}
    new_plans.update({f'CN76:{key}': plan for key, plan in budget_plans.items()})
    new_plans.update(cn77.plans(calendar, panel))
    new_plans.update(cn78.plans(calendar, panel))
    new_plans.update(cn79.plans(calendar, panel))
    new_plans.update(cn80.plans(calendar, panel))
    new_plans.update(cn81.plans(calendar, panel))
    new_plans.update(cn82.plans(calendar, panel))
    new_plans.update(cn83.plans(calendar, panel))
    for capital, scenario in books:
        multiplier, delay = lab.SCENARIOS[scenario]
        book = books[capital, scenario]
        for key, plan in new_plans.items():
            first = min(plan)
            replay_days = calendar[calendar.index(first):]
            position_log = []
            daily, orders, _, gaps = simulate(capital, plan, replay_days, bars, flags, multiplier, delay,
                                              limits=limits, position_log=position_log)
            if gaps or daily.cash.min() < -1e-7:
                raise ValueError(f'{key} 账户存在未解释权益')
            holdings = pd.DataFrame(position_log, columns=POSITION_FIELDS)
            reconcile(daily, orders, holdings, capital)
            book[key] = account(replay_days, capital, daily, holdings=holdings)
        first = book['CN82:VOL12_60']
        second = book['CN83:MOM3_VOL12']
        replay_days = calendar[calendar.index(first['start']):]
        if len(replay_days) != len(first['nav']) or len(replay_days) != len(second['nav']):
            raise ValueError('CN84 成员账户与公共交易日序列不一致')
        blended = cn84.blend_accounts(first, second, capital)
        blended.index = pd.Index(replay_days)
        book[cn84.KEY] = account(replay_days, capital, blended)

    if hashes != sources():
        raise ValueError('回放期间源文件变更')
    expected = set(STRATEGIES) | {'CN60:B', 'B:'+volume_start, 'B:'+months[1]}
    for identity, book in books.items():
        if book.keys() != expected:
            raise ValueError(f'策略账户不完整：{identity} {expected.symmetric_difference(book)}')
        for key in STRATEGIES:
            first = book[key]['start']
            benchmark = 'CN60:B' if first == start else 'B:'+first
            if book[benchmark]['start'] != first or len(book[benchmark]['nav']) != len(book[key]['nav']):
                raise ValueError(f'同期基准不匹配：{key}')
            book[key]['benchmark'] = benchmark
    STORE.mkdir(parents=True, exist_ok=True)
    for (capital, scenario), book in books.items():
        payload = dict(capital=capital, scenario=scenario, days=calendar[calendar.index(volume_start):],
                       accounts=book, strategies=STRATEGIES, sources=hashes)
        with NamedTemporaryFile('w', dir=STORE, delete=False) as stream:
            json.dump(dict(payload=payload, sha256=checksum(payload)), stream, allow_nan=False)
        Path(stream.name).replace(STORE/f'{capital}-{scenario}.json')
    _write_status_manifest(hashes)
    print(f'{len(books)} 组账户，每组 {len(book)} 条净值（含不同起点的基准）')
    return True


def read(capital, scenario):
    if capital not in lab.CAPITALS or scenario not in lab.SCENARIOS:
        raise ValueError('未知本金或情景')
    path = STORE/f'{capital}-{scenario}.json'
    source_hashes = sources()
    stat = path.stat()
    signature = (stat.st_ino, stat.st_mtime_ns, stat.st_size,
                 tuple(sorted(source_hashes.items())))
    cached = _READ_CACHE.get((str(path), capital, scenario))
    if cached and cached[0] == signature:
        return cached[1]
    saved = json.loads(path.read_bytes())
    payload = saved['payload']
    if (checksum(payload) != saved['sha256'] or payload['sources'] != source_hashes
            or (payload['capital'], payload['scenario']) != (capital, scenario)):
        raise ValueError('净值数据已变更，请重新生成')
    _READ_CACHE[(str(path), capital, scenario)] = (signature, payload)
    return payload


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rebuild', action='store_true', help='忽略有效缓存并重放全部账户')
    build(force=parser.parse_args().rebuild)
