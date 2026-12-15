"""Loopback-only research studio. No shell, broker, download or forward-record operations."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from uuid import uuid4

from . import lab
from .forward import checksum
from .freeze import ROOT, digest

HERE = Path(__file__).resolve().parent
STORE = ROOT/'studio'
HOST = '127.0.0.1:8876'
POOL = ThreadPoolExecutor(max_workers=1)
MUTEX = Lock()
ARCHIVE = {'index.html', 'forward.html', 'audit.json', *re.findall(r'href="([a-z_0-9]+\.csv)"',
           (HERE/'workbench.html').read_text())}
VERSION = checksum({path.name: digest(path) for path in [*HERE.glob('*.py'), HERE/'CN21-plan.md', HERE/'CN14.lock.json']})


def stamp():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def save(path, payload):
    with NamedTemporaryFile('w', dir=STORE, delete=False, encoding='utf8') as stream:
        json.dump(payload, stream, ensure_ascii=False, allow_nan=False)
    Path(stream.name).replace(path)


def records(prefix):
    return sorted((json.loads(path.read_text()) for path in STORE.glob(prefix+'-*.json')),
                  key=lambda row: row['created'], reverse=True)


def text(value, limit):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
        raise ValueError(f'请输入 1–{limit} 个字符')
    return value.strip()


def execute(job):
    path = STORE/f"job-{job['id']}.json"

    def progress(message):
        job.update(status='running', progress=message)
        save(path, job)

    try:
        result, trades = lab.experiment(job['selected'], job['blend'], progress)
        data = STORE/f"{job['id']}.json"
        trades.to_csv(data.with_suffix('.csv'), index=False)
        save(data, result)
        job.update(status='done', progress='已完成', result_hash=digest(data), trades_hash=digest(data.with_suffix('.csv')))
    except Exception as error:
        job.update(status='failed', progress=f'{type(error).__name__}: {error}')
    job.update(finished=stamp())
    save(path, job)


def submit(payload, routes):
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
    if parent not in [node['id'] for node in routes]:
        raise ValueError('无效研究节点')
    with MUTEX:
        if sum(row['status'] in ('queued','running') for row in records('job')) >= 5:
            raise ValueError('本机队列已满，请稍后再试')
        job = dict(id=uuid4().hex, created=stamp(), title=text(payload.get('title'), 100),
                   selected=selected, blend=blend, parent=parent, version=VERSION, snapshot=lab.SNAPSHOT,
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
            return self.send(dict(routes=self.server.routes, models=lab.MODELS, jobs=records('job'),
                                  notes=records('note'), version=VERSION, end=lab.validation.DEVELOPMENT_END))
        if self.path in self.server.docs:
            return self.send(self.server.docs[self.path].read_bytes(), 'text/plain')
        match = re.fullmatch(r'/runs/([a-f0-9]{32})\.(json|csv)', self.path)
        if match:
            key, suffix = match.groups()
            path = STORE/f'{key}.{suffix}'
            meta = STORE/f'job-{key}.json'
            if meta.exists():
                job = json.loads(meta.read_text())
                expected = job.get('result_hash' if suffix == 'json' else 'trades_hash')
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
            if self.path == '/api/run':
                return self.send(submit(payload, self.server.routes), code=202)
            if self.path == '/api/note':
                parent = payload.get('parent')
                if parent not in [node['id'] for node in self.server.routes]+[job['id'] for job in records('job')]:
                    raise ValueError('未找到关联记录')
                note = dict(id=uuid4().hex, created=stamp(), parent=parent, body=text(payload.get('body'), 1200))
                save(STORE/f"note-{note['id']}.json", note)
                return self.send(note, code=201)
            self.send_error(404)
        except (ValueError, RecursionError) as error:
            self.send({'error': str(error)}, code=400)


def main():
    with ThreadingHTTPServer(('127.0.0.1', 8876), Handler) as server:
        server.routes = json.loads((HERE/'routes.json').read_text())
        server.docs = {'/protocol': HERE/'CN21-plan.md'}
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
