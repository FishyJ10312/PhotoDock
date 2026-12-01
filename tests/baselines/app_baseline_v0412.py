from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import os
import secrets
import socket
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from core import Library, SUPPORTED, ClosingError
from receiver import Receiver

BASE = Path(__file__).resolve().parent


def lan_addresses():
    found = set()
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            if not item[4][0].startswith('127.'):
                found.add(item[4][0])
    except OSError:
        pass
    try:
        # No packet is sent; choose the local route address.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('192.0.2.1', 9))
            found.add(s.getsockname()[0])
    except OSError:
        pass
    return sorted(found)


def make_server(lib, receiver, port):
    token = secrets.token_urlsafe(32)
    try:
        from imaging import Composer
        composer = Composer(lib)
        imaging_error = ''
    except ImportError:
        composer = None
        imaging_error = '图像处理依赖未安装；无线接收不受影响'

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, data, status=200, content_type='application/json; charset=utf-8'):
            if not isinstance(data, bytes):
                data = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def valid_host(self):
            host = self.headers.get('Host', '')
            return host in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}')

        def file(self, path, mime=None):
            if not path.is_file():
                self.send({'error': '文件不存在'}, 404)
                return
            self.send(path.read_bytes(), content_type=mime or mimetypes.guess_type(path.name)[0] or 'application/octet-stream')

        def do_GET(self):
            try:
                with lib.operation('HTTP request'):
                    self._get()
            except ClosingError as e:
                self.send({'error':str(e), 'shutdown':lib.shutdown_status}, 503)

        def _get(self):
            if not self.valid_host():
                self.send({'error': 'Invalid host'}, 403); return
            url = urlparse(self.path)
            path = url.path
            if path == '/':
                html = (BASE / 'web/index.html').read_text().replace('__TOKEN__', token)
                self.send(html.encode(), content_type='text/html; charset=utf-8')
            elif path in ('/app.js', '/style.css'):
                self.file(BASE / 'web' / path[1:])
            elif path == '/api/state':
                cfg = {k: v for k, v in lib.config.items() if k != 'password'}
                jobs = lib.rows('SELECT id,mode,status,progress,error,created,params,output FROM jobs ORDER BY created DESC LIMIT 20')
                for job in jobs:
                    try:
                        options = json.loads(job.pop('params'))
                    except (ValueError, TypeError):
                        options = {}
                    job['preview'] = bool(options.get('preview', False))
                    job['can_compare'] = options.get('version') in ('0.3.0','0.3.1','0.4.0','0.4.1','0.4.2','0.4.3','0.4.4','0.4.5','0.4.6','0.4.7','0.4.8','0.4.9','0.4.10','0.4.11','0.4.12')
                    job['reference_fullres'] = options.get('comparison_reference') == 'png_output'
                    job['format'] = Path(job.pop('output')).suffix.lstrip('.') or 'jpg'
                self.send({'version':'0.4.12','config': cfg, 'running': receiver.running, 'clients': receiver.clients,
                           'addresses': lan_addresses(), 'imaging': composer is not None, 'imaging_error': imaging_error,
                           'storage_error': lib.storage_error,
                           'shutdown': lib.shutdown_status,
                           'assets': lib.rows('SELECT * FROM assets ORDER BY created DESC LIMIT 300'),
                           'receipts': lib.rows('SELECT id,name,status,error FROM receipts ORDER BY created DESC LIMIT 30'),
                           'events': lib.rows('SELECT * FROM events ORDER BY id DESC LIMIT 30'),
                           'jobs': jobs,
                           'pending_count': lib.rows("SELECT (SELECT count(*) FROM receipts WHERE status IN ('queued','processing','error')) + (SELECT count(*) FROM assets WHERE backup IN ('pending','error')) n")[0]['n'],
                           'counts': lib.rows("SELECT count(*) total,coalesce(sum(bytes),0) bytes,sum(backup='done') backed_up FROM assets")[0]})
            elif path.startswith('/preview/'):
                aid = path.split('/')[-1]
                if len(aid) != 32 or not all(c in '0123456789abcdef' for c in aid):
                    self.send({'error': 'Invalid id'}, 404); return
                self.file(lib.root / 'previews' / (aid + '.jpg'))
            elif path.startswith('/export/'):
                jid = path.split('/')[-1]
                rows = lib.rows("SELECT output FROM jobs WHERE id=? AND status='done'", (jid,))
                if not rows:
                    self.send({'error': '未找到成片'}, 404)
                else:
                    output = Path(rows[0]['output'])
                    kind = parse_qs(url.query).get('file',['image'])[0]
                    if kind == 'recipe':
                        self.file(output.with_suffix('.json'), 'application/json; charset=utf-8')
                    elif kind == 'reference':
                        reference = output.with_name(jid + '.reference.png')
                        self.file(reference if reference.is_file() else output.with_name(jid + '.reference.jpg'))
                    elif kind == 'image':
                        self.file(output)
                    else:
                        self.send({'error':'未知导出类型'},400)
            else:
                self.send({'error': 'Not found'}, 404)

        def do_POST(self):
            try:
                with lib.operation('HTTP request'):
                    self._post()
            except ClosingError as e:
                self.send({'error':str(e), 'shutdown':lib.shutdown_status}, 503)

        def _post(self):
            if not self.valid_host() or not secrets.compare_digest(self.headers.get('X-PhotoDock-Token', ''), token):
                self.send({'error': 'Invalid local session'}, 403); return
            origin = self.headers.get('Origin')
            if origin and origin not in (f'http://127.0.0.1:{self.server.server_port}', f'http://localhost:{self.server.server_port}'):
                self.send({'error': 'Invalid origin'}, 403); return
            temp = None
            received_complete = False
            try:
                url = urlparse(self.path)
                size = int(self.headers.get('Content-Length', '0'))
                if url.path == '/api/import':
                    if not 0 < size <= 8 * 1024 ** 3:
                        raise ValueError('单个文件需介于 1 字节与 8GB 之间')
                    name = parse_qs(url.query).get('name', [''])[0]
                    if Path(name).suffix.lower() not in SUPPORTED:
                        raise ValueError('不支持的媒体格式')
                    temp = lib.root / 'inbox' / (uuid.uuid4().hex + '.upload')
                    remaining = size
                    self.connection.settimeout(120)
                    with temp.open('xb') as f:
                        while remaining:
                            chunk = self.rfile.read(min(1024 * 1024, remaining))
                            if not chunk:
                                raise ValueError('上传中断，未归档')
                            f.write(chunk); remaining -= len(chunk)
                    received_complete = True
                    rid = lib.enqueue(temp, name, '本地导入')
                    self.send({'id': rid}); return
                if size > 64 * 1024 or size < 0:
                    raise ValueError('请求过大')
                body = json.loads(self.rfile.read(size) or b'{}')
                if not isinstance(body, dict):
                    raise ValueError('Invalid request')
                if url.path == '/api/receiver':
                    if body.get('start'):
                        receiver.start()
                    else:
                        receiver.stop()
                        lib.event('无线接收已暂停')
                    self.send({'running': receiver.running})
                elif url.path == '/api/credentials':
                    self.send({'username': lib.config['username'], 'password': lib.config['password']})
                elif url.path == '/api/settings':
                    if receiver.running and 'ftp_port' in body and int(body['ftp_port']) != lib.config['ftp_port']:
                        raise ValueError('修改端口前请先暂停接收')
                    lib.settings(body)
                    self.send({'ok': True})
                elif url.path == '/api/retry':
                    lib.retry(); self.send({'ok': True})
                elif url.path == '/api/compose':
                    if composer is None:
                        raise ValueError(imaging_error)
                    self.send({'id': composer.submit(body)})
                else:
                    self.send({'error': 'Not found'}, 404)
            except Exception as e:
                self.send({'error': str(e)}, 400)
            finally:
                if temp is not None and not received_complete:
                    temp.unlink(missing_ok=True)

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    return server


def main():
    parser = argparse.ArgumentParser(description='PhotoDock v0.4.12 · local camera inbox')
    parser.add_argument('--data', default=str(BASE / 'data'))
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--receive', action='store_true', help='Start LAN FTP receiver immediately')
    args = parser.parse_args()
    logging.getLogger('pyftpdlib').setLevel(logging.WARNING)
    lib = Library(args.data)
    receiver = Receiver(lib)
    server = make_server(lib, receiver, args.port)
    if args.receive:
        receiver.start()
    print(f'PhotoDock v0.4.12: http://127.0.0.1:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            receiver.stop()
        finally:
            server.server_close()
            result = lib.close()
            if not result['closed']:
                logging.getLogger(__name__).warning('应用退出等待未完成：%s；下次启动将恢复未完成收件/标记中断合成', ', '.join(result['unfinished']))


if __name__ == '__main__':
    main()
