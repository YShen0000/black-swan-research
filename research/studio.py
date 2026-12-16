"""Loopback-only research studio. No shell, broker, download or forward-record operations."""
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from uuid import uuid4

import pandas as pd

from . import (catalog, lab, registry as experiment_registry, risk_order, rv60, sources,
               strategy_catalog, swan_history, swan_increment)
from .forward import checksum
from .freeze import ROOT, digest

HERE = Path(__file__).resolve().parent
STORE = ROOT/'studio'
HOST = '127.0.0.1:8876'
POOL = ThreadPoolExecutor(max_workers=1)
MUTEX = Lock()
REPLAY_LOCK = Lock()
REPLAYS = {'rv60': rv60.audit, 'risk_order': risk_order.audit,
           'swan_history': swan_history.audit, 'swan_increment': swan_increment.audit}
ARCHIVE = {'index.html', 'forward.html', 'audit.json', *re.findall(r'href="([a-z_0-9]+\.csv)"',
           (HERE/'workbench.html').read_text())}
VERSION = checksum({path.name: digest(path) for path in [*HERE.glob('*.py'), *HERE.glob('CN*-plan.md'),
                                                       HERE/'CN14.lock.json', HERE/'ARCHITECTURE.md',
                                                       HERE/'PLATFORM_COMPARISON.md',
                                                       HERE/'strategy_catalog.json', HERE/'routes.json',
                                                       HERE/'branches.json', HERE/'experiments.json',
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


def save(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile('w', dir=path.parent, delete=False, encoding='utf8') as stream:
        json.dump(payload, stream, ensure_ascii=False, allow_nan=False)
    Path(stream.name).replace(path)


def records(prefix):
    return sorted((json.loads(path.read_text()) for path in STORE.glob(prefix+'-*.json')),
                  key=lambda row: row['created'], reverse=True)


def text(value, limit):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
        raise ValueError(f'请输入 1–{limit} 个字符')
    return value.strip()


def reproduce(name):
    if not isinstance(name, str) or name not in REPLAYS:
        raise ValueError('只支持已登记的因子审计')
    if not REPLAY_LOCK.acquire(blocking=False):
        raise ValueError('正在复算另一项审计，请稍后再试')
    try:
        report, rows = REPLAYS[name]()
        fingerprint = hashlib.sha256(rows.to_csv(index=False).encode()).hexdigest()
        report['csv_sha256'] = fingerprint
        archived = json.loads((ROOT/f'{name}.json').read_bytes())
        if (digest(ROOT/f'{name}.csv') != fingerprint or
                json.loads(json.dumps(report, allow_nan=False)) != archived):
            raise ValueError('复算与本机明细或汇总不一致，原文件未改动')
        return dict(rows=len(rows), sha256=fingerprint, checked=stamp())
    finally:
        REPLAY_LOCK.release()


def execute(job):
    path = STORE/f"job-{job['id']}.json"
    run_dir = STORE/'runs'/job['id']
    run_dir.mkdir(parents=True, exist_ok=True)

    def progress(message):
        job.update(status='running', progress=message)
        save(path, job)

    try:
        cash_log = []
        result, trades = lab.experiment(job['selected'], job['blend'], progress, cash_log=cash_log)
        data = run_dir/'result.json'
        trades_path = run_dir/'trades.csv'
        trades.to_csv(trades_path, index=False)
        cash = run_dir/'cash.csv'
        pd.concat(cash_log, ignore_index=True).to_csv(cash, index=False, na_rep='0', float_format='%.12g')
        save(data, result)
        job.update(status='done', progress='已完成', result_hash=digest(data), cash_hash=digest(cash),
                   trades_hash=digest(trades_path), artifact_dir=str(run_dir.relative_to(STORE)))
    except Exception as error:
        job.update(status='failed', progress=f'{type(error).__name__}: {error}')
    job.update(finished=stamp())
    save(path, job)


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
                   status='queued', progress='排队中')
        save(STORE/f"job-{job['id']}.json", job)
        POOL.submit(execute, job.copy())
    return job


class Handler(BaseHTTPRequestHandler):
    def send(self, content, kind='application/json', code=200):
        if not isinstance(content, bytes):
            content = json.dumps(content, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', kind+'; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.headers.get('Host') != HOST:
            return self.send_error(403)
        if self.path == '/':
            return self.send((HERE/'studio.html').read_bytes(), 'text/html')
        if self.path == '/api/state':
            return self.send(dict(routes=self.server.routes, branches=self.server.branches, presets=PRESETS,
                                  catalog=self.server.strategy_catalog, experiments=self.server.experiments,
                                  registry_hash=REGISTRY_HASH, data_health=self.server.data_health,
                                  source_health=self.server.source_health, models=lab.MODELS,
                                  jobs=records('job'), notes=records('note'), version=VERSION,
                                  end=lab.validation.DEVELOPMENT_END))
        if self.path == '/api/catalog':
            return self.send(self.server.strategy_catalog)
        if self.path == '/api/data':
            return self.send(catalog.inspect())
        if self.path == '/api/sources':
            return self.send(sources.inspect())
        if self.path in self.server.docs:
            return self.send(self.server.docs[self.path].read_bytes(), 'text/plain')
        check = re.fullmatch(r'/checks/([a-z0-9_]+)\.(json|csv)', self.path)
        if check and (check[1] == 'seats' or check[1] in REPLAYS):
            name, suffix = check.groups()
            report, detail = ROOT/f'{name}.json', ROOT/f'{name}.csv'
            if not report.is_file() or not detail.is_file():
                return self.send({'error': f'本机缺少审计结果，请先运行 python3 -m research.{name}'}, code=404)
            try:
                data = json.loads(report.read_bytes())
                if digest(detail) != data['csv_sha256']:
                    raise ValueError('CSV changed')
            except (ValueError, KeyError, TypeError):
                return self.send({'error': '审计文件不完整或明细指纹不一致，请重新生成。'}, code=409)
            if suffix == 'csv':
                return self.send(detail.read_bytes(), 'text/csv')
            return self.send(data)
        match = re.fullmatch(r'/runs/([a-f0-9]{32})\.(json|csv|cash\.csv)', self.path)
        if match:
            key, suffix = match.groups()
            filenames = {'json': 'result.json', 'csv': 'trades.csv', 'cash.csv': 'cash.csv'}
            path = STORE/'runs'/key/filenames[suffix]
            if not path.exists():
                path = STORE/f'{key}.{suffix}'
            meta = STORE/f'job-{key}.json'
            if meta.exists():
                job = json.loads(meta.read_text())
                expected = job.get({'json':'result_hash', 'csv':'trades_hash', 'cash.csv':'cash_hash'}[suffix])
                if job['status'] == 'done' and path.exists() and digest(path) == expected:
                    return self.send(path.read_bytes(), 'application/json' if suffix == 'json' else 'text/csv')
                return self.send({'error': '结果未完成或指纹不一致'}, code=409)
        name = self.path.removeprefix('/archive/')
        if self.path.startswith('/archive/') and name in ARCHIVE and (ROOT/name).is_file():
            kind = {'.html':'text/html', '.json':'application/json', '.csv':'text/csv'}
            return self.send((ROOT/name).read_bytes(), kind[Path(name).suffix])
        self.send_error(404)

    def do_POST(self):
        if (self.headers.get('Host') != HOST or self.headers.get('Origin') != 'http://'+HOST
                or self.headers.get_content_type() != 'application/json'):
            return self.send_error(403)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 8192:
                raise ValueError('请求长度不正确')
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError('需要 JSON 对象')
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


def main():
    global SERVER_ROUTES, SERVER_BRANCHES, SERVER_EXPERIMENTS, REGISTRY_HASH
    with ThreadingHTTPServer(('127.0.0.1', 8876), Handler) as server:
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
        server.data_health = catalog.inspect()
        server.source_health = sources.inspect()
        server.docs = {'/protocol': HERE/'PROTOCOL.md', '/learning': HERE/'CN22-plan.md',
                       '/architecture': HERE/'ARCHITECTURE.md',
                       '/platform-comparison': HERE/'PLATFORM_COMPARISON.md',
                       '/registry': HERE/'experiments.json', '/catalog': HERE/'strategy_catalog.json',
                       '/plans/CN21': HERE/'CN21-plan.md',
                       '/framework': HERE/'FRAMEWORK.md', '/cash': HERE/'CN23-plan.md',
                       '/plans/CN25': HERE/'CN25-plan.md', '/plans/CN26': HERE/'CN26-plan.md',
                       '/plans/CN27': HERE/'CN27-plan.md', '/plans/CN28': HERE/'CN28-plan.md',
                       '/plans/CN29': HERE/'CN29-plan.md'}
        for node in server.routes:
            source = (HERE.parent/node['source']).resolve()
            if not source.is_relative_to(HERE.parent) or source.suffix != '.md' or not source.is_file():
                raise ValueError(node['source'])
            server.docs['/docs/'+node['id']] = source
        STORE.mkdir(parents=True, exist_ok=True)
        for job in records('job'):
            if job['status'] in ('queued','running'):
                job.update(status='failed', progress='服务中断，未采纳；请重新发起', finished=stamp())
                save(STORE/f"job-{job['id']}.json", job)
        print('http://'+HOST, flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
