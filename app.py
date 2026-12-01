from __future__ import annotations

import argparse
import io
import json
import logging
import mimetypes
import os
import secrets
import socket
import stat
import subprocess
import sys
import threading
import tempfile
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from core import Library, SUPPORTED, ClosingError, digest
from receiver import Receiver
from job_history import public_jobs, job_page
from import_service import ImportService
from asset_catalog import asset_page, asset_details, reveal_asset
from review_workspace import NOTE_FIELDS, asset_info, set_rating, get_draft, save_draft, set_ratings
import named_drafts
import vision_faces
from asset_relink import RelinkService
from native_picker import NativeFolderPicker
from receipt_history import day_groups, receipt_page
import batch_report
import asset_flags
from xmp_sync import XmpSyncService
from xmp_auto import AutoXmpService
from desktop_runtime import DataRootLease, DesktopRuntime
from version import APP_VERSION

BASE = Path(__file__).resolve().parent
# A second browser tab must not start a second full editing-image decode.
# This lock is independent of the receiver and is never waited on.
EDITOR_PREVIEW_LOCK = threading.Lock()
REVIEW_IMAGE_LOCK = threading.Lock()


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


def make_server(lib, receiver, port, *, desktop_control=False):
    token = secrets.token_urlsafe(32)
    imports = ImportService(lib)
    verifier = batch_report.BatchVerifier(lib, lambda *a, **k: imports.card_runner(*a, **k))
    relink = RelinkService(lib)
    xmp_sync = XmpSyncService(lib)
    xmp_auto = AutoXmpService(lib,xmp_sync)
    folder_picker = NativeFolderPicker(lib)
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

        def send(self, data, status=200, content_type='application/json; charset=utf-8', headers=None):
            if not isinstance(data, bytes):
                data = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'")
            for key,value in (headers or {}).items(): self.send_header(key,str(value))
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
            if urlparse(self.path).path == '/api/desktop/status':
                if not self.valid_host():
                    self.send({'error': 'Invalid host'}, 403)
                elif not desktop_control:
                    self.send({'error': 'Not found'}, 404)
                else:
                    # This read-only identity remains available while draining;
                    # it neither touches the database nor opens a camera.
                    self.send(dict(self.server.desktop.identity(), status=self.server.desktop.status()))
                return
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
                html = (BASE / 'web/index.html').read_text().replace('__TOKEN__', token).replace('__VERSION__', APP_VERSION)
                self.send(html.encode(), content_type='text/html; charset=utf-8')
            elif path in ('/xmp-auto.js', '/xmp-sync.js', '/ui-controls.js', '/ui-core.css', '/relink.js', '/relink.css', '/designs.js', '/designs.css', '/batch_report.js', '/database_backup.js', '/ui-icons.svg', '/vendor/basecoat.js', '/vendor/select.js', '/app.js', '/settings.js', '/cameras.js', '/imports.js', '/import_details.js', '/import_history.js', '/library.js', '/asset_details.js', '/review.js', '/drafts.js', '/batch_ratings.js', '/workspace.css', '/review.css', '/style.css', '/brush.js', '/brush.css', '/group_rescue.js', '/sequence.js'):
                self.file(BASE / 'web' / path[1:])
            elif path == '/api/xmp-sync/status':
                try:self.send(xmp_sync.status({'id':parse_qs(url.query).get('id',[''])[0]}))
                except ValueError as error:self.send({'error':str(error)},400)
            elif path == '/api/assets/relink/status':
                try:self.send(relink.status({'id':parse_qs(url.query).get('id',[''])[0]}))
                except ValueError as error:self.send({'error':str(error)},400)
            elif path == '/api/state':
                cfg = {k: v for k, v in lib.config.items() if k != 'password'}
                from xmp_backup import summary as xmp_backup_summary
                xmp_counts=xmp_backup_summary(lib)
                jobs = public_jobs(lib.rows('SELECT id,mode,status,progress,error,created,params,output FROM jobs ORDER BY rowid DESC LIMIT 20'),
                                   composer.job_controls() if composer else None)
                self.send({'version':APP_VERSION,'config': cfg, 'running': receiver.running, 'clients': receiver.clients,
                           'addresses': lan_addresses(), 'imaging': composer is not None, 'imaging_error': imaging_error,
                           'people_model': bool(composer and composer.people_model), 'face_analysis': vision_faces.available(),
                           'imaging_revision': getattr(composer, 'alignment_revision', None),
                           'composition_control_revision': getattr(composer, 'control_revision', None),
                           'storage_error': lib.storage_error,
                           'shutdown': lib.shutdown_status,
                           'assets': lib.rows('SELECT assets.*'+NOTE_FIELDS+asset_flags.FLAG_FIELDS+' FROM assets ORDER BY created DESC LIMIT 300'),
                           'receipts': lib.rows('SELECT id,name,status,error,created FROM receipts ORDER BY created DESC LIMIT 30'),
                           'receipt_days': day_groups(lib),
                           'events': lib.rows('SELECT * FROM events ORDER BY id DESC LIMIT 30'),
                           'jobs': jobs,
                           'pending_count': lib.rows("SELECT (SELECT count(*) FROM receipts WHERE status IN ('queued','processing','error')) + (SELECT count(*) FROM assets WHERE backup IN ('pending','error')) n")[0]['n']+xmp_counts.get('pending',0)+xmp_counts.get('error',0),
                           'xmp_backups':xmp_counts,
                           'database_backup': lib.database_backup_status(),
                           'counts': lib.rows("SELECT count(*) total,coalesce(sum(bytes),0) bytes,sum(backup='done') backed_up FROM assets")[0]})
            elif path == '/api/receipts':
                query = parse_qs(url.query, keep_blank_values=True)
                try:
                    if any(len(v)!=1 for v in query.values()):raise ValueError('接收记录参数重复')
                    self.send(receipt_page(lib,{k:v[0] for k,v in query.items()}))
                except ValueError as error:self.send({'error':str(error)},400)
            elif path == '/api/jobs':
                query = parse_qs(url.query, keep_blank_values=True)
                try:
                    if len(query.get('before', [])) > 1:
                        raise ValueError('历史记录游标无效，请重新打开历史记录')
                    self.send(job_page(lib, query.get('before', [None])[0],
                                       controls=composer.job_controls() if composer else None))
                except ValueError as error:
                    self.send({'error': str(error)}, 400)
            elif path == '/api/imports/state':
                self.send(imports.state())
            elif path.startswith('/api/brush-tracks/'):
                try:
                    if composer is None: raise ValueError(imaging_error)
                    self.send(composer.tracker.state(path[len('/api/brush-tracks/'):]))
                except (ValueError, OSError) as error:
                    self.send({'error': str(error)}, 400)
            elif path.startswith('/brush-track-mask/'):
                if composer is None:
                    self.send({'error': imaging_error}, 400); return
                parts = path[len('/brush-track-mask/'):].split('/')
                if len(parts) != 3:
                    self.send({'error': '无效的追踪遮罩编号'}, 404); return
                if not EDITOR_PREVIEW_LOCK.acquire(blocking=False):
                    self.send({'error': '另一张编辑预览正在加载，请稍后重试'}, 429); return
                try:
                    self.send(composer.tracker.preview(*parts), content_type='image/png')
                except (ValueError, OSError) as error:
                    self.send({'error': str(error)}, 400)
                finally:
                    EDITOR_PREVIEW_LOCK.release()
            elif path.startswith('/preview/'):
                aid = path.split('/')[-1]
                if len(aid) != 32 or not all(c in '0123456789abcdef' for c in aid):
                    self.send({'error': 'Invalid id'}, 404); return
                self.file(lib.root / 'previews' / (aid + '.jpg'))
            elif path.startswith('/brush-preview/'):
                self.brush_preview(path[len('/brush-preview/'):])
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
                    elif kind == 'display':
                        display = output.with_name(jid + '.display.jpg')
                        self.file(display if display.is_file() else output)
                    else:
                        self.send({'error':'未知导出类型'},400)
            else:
                self.send({'error': 'Not found'}, 404)

        def brush_preview(self, aid):
            # No client-supplied path or decode parameters enter this endpoint.
            if len(aid) != 32 or not all(c in '0123456789abcdef' for c in aid):
                self.send({'error': 'Invalid id'}, 404)
                return
            if not EDITOR_PREVIEW_LOCK.acquire(blocking=False):
                self.send({'error': '另一张编辑预览正在加载，请稍后重试'}, 429)
                return
            try:
                try:
                    asset = lib.asset(aid)
                except (ValueError, KeyError):
                    self.send({'error': '未找到照片'}, 404)
                    return
                source = Path(asset['path'])
                if source.suffix.lower() not in ('.jpg', '.jpeg', '.png', '.tif', '.tiff'):
                    self.send({'error': '画笔编辑支持 JPEG、PNG、TIFF；RAW 和视频仅可归档'}, 400)
                    return
                def identity():
                    current = source.lstat()
                    if not stat.S_ISREG(current.st_mode):
                        raise ValueError('照片位置不再是普通原片文件，请重新检查来源')
                    return (current.st_dev, current.st_ino, current.st_size,
                            current.st_mtime_ns, current.st_ctime_ns)
                before = identity()
                if before[2] != asset['bytes'] or digest(source) != asset['sha']:
                    raise ValueError('原片内容已变化，请恢复原片或重新导入')
                if identity() != before:
                    raise ValueError('照片在核对期间已变化，请重试')
                from imaging import read_rgb
                from PIL import Image, ImageCms
                pixels = read_rgb(source, 4000)
                if identity() != before or digest(source) != asset['sha'] or identity() != before:
                    raise ValueError('照片在加载期间已变化，本次未提供编辑预览')
                with io.BytesIO() as buffer:
                    with Image.fromarray(pixels) as image:
                        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
                        image.save(buffer, format='JPEG', quality=90, icc_profile=profile)
                    payload = buffer.getvalue()
                del pixels
            except Exception as error:
                self.send({'error': str(error)}, 400)
                return
            finally:
                EDITOR_PREVIEW_LOCK.release()
            self.send(payload, content_type='image/jpeg')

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
                limit = 1024 * 1024 if url.path in ('/api/compose', '/api/brush-tracks', '/api/studio-draft/save', '/api/drafts/create', '/api/drafts/save', '/api/assets/relink/scan', '/api/assets/relink/apply') else 8 * 1024 * 1024 if url.path in ('/api/reports/summary', '/api/reports/export') else 64 * 1024
                if size > limit or size < 0:
                    raise ValueError('请求过大')
                body = json.loads(self.rfile.read(size) or b'{}')
                if not isinstance(body, dict):
                    raise ValueError('Invalid request')
                if url.path == '/api/desktop/status':
                    if not desktop_control:
                        self.send({'error': 'Not found'}, 404); return
                    self.send(dict(self.server.desktop.identity(),
                                   status=self.server.desktop.status(ignore_http_operations=1)))
                elif url.path == '/api/desktop/stop':
                    if not desktop_control:
                        self.send({'error': 'Not found'}, 404); return
                    expected = body.get('expected_instance_id')
                    if not isinstance(expected, str) or expected != self.server.desktop.instance_id:
                        self.send({'error': 'instance_mismatch'}, 409); return
                    result = self.server.desktop.stop(expected_instance_id=expected, ignore_http_operations=1)
                    self.send(result, 200 if result['ok'] else 409)
                elif url.path == '/api/receiver':
                    if body.get('start'):
                        receiver.start()
                    else:
                        receiver.stop()
                        lib.event('无线接收已暂停')
                    self.send({'running': receiver.running})
                elif url.path == '/api/credentials/regenerate':
                    if receiver.running:
                        raise ValueError('更换密码前请先暂停接收')
                    self.send({'username': lib.config['username'], 'password': lib.regenerate_password()})
                elif url.path == '/api/credentials':
                    self.send({'username': lib.config['username'], 'password': lib.config['password']})
                elif url.path == '/api/settings':
                    if receiver.running and 'ftp_port' in body and int(body['ftp_port']) != lib.config['ftp_port']:
                        raise ValueError('修改端口前请先暂停接收')
                    lib.settings(body)
                    self.send({'ok': True})
                elif url.path in ('/api/folders/pick','/api/folders/pick/status','/api/folders/pick/cancel'):
                    action = url.path.rsplit('/',1)[-1]
                    self.send({'pick':folder_picker.start,'status':folder_picker.status,'cancel':folder_picker.cancel}[action](body))
                elif url.path in ('/api/folders', '/api/folders/create'):
                    target = body.get('target')
                    if target not in ('library', 'nas', 'relink') or (target == 'relink' and url.path.endswith('/create')):
                        raise ValueError('请选择原片目录或 NAS 目录')
                    with lib.lock:
                        cfg = dict(lib.config)
                    creating = url.path.endswith('/create')
                    request = {'action': 'mkdir' if creating else 'browse', 'root': str(lib.root), 'target': target,
                               'path': body.get('path') or cfg.get(target) or '/Volumes',
                               'current': cfg.get(target,''), 'other': cfg['nas' if target == 'library' else 'library']}
                    if creating:
                        request.update(name=body.get('name'), identity=body.get('identity'))
                    try:
                        result=lib._storage_process(request,5)
                        self.send(result)
                    except subprocess.TimeoutExpired:
                        if creating:
                            raise ValueError('创建结果尚未确认；请重新打开此目录检查后再操作，存储设置未改变')
                        raise ValueError('目录响应超时；请检查磁盘或 NAS 连接后重试，现有存储位置未改变')
                elif url.path == '/api/imports/browse':
                    self.send(imports.browse(body.get('path')))
                elif url.path == '/api/imports/discover':
                    self.send(imports.discover(body.get('backend')))
                elif url.path == '/api/imports/scan':
                    self.send(imports.scan(body))
                elif url.path == '/api/imports/scan/cancel':
                    self.send(imports.cancel_scan(body))
                elif url.path == '/api/imports/entries':
                    self.send(imports.entries(body))
                elif url.path == '/api/imports/task_entries':
                    self.send(imports.task_entries(body))
                elif url.path == '/api/imports/task_history':
                    self.send(imports.task_history(body))
                elif url.path == '/api/library':
                    self.send(asset_page(lib, body))
                elif url.path == '/api/review/info':
                    self.send(asset_info(lib,body))
                elif url.path == '/api/review/rating':
                    self.send(set_rating(lib,body))
                elif url.path.startswith('/api/xmp-auto/'):
                    action=url.path.rsplit('/',1)[-1]
                    if action not in ('status','retry'):raise ValueError('无效的自动保存操作')
                    self.send(getattr(xmp_auto,action)(body))
                elif url.path.startswith('/api/xmp-sync/'):
                    action=url.path.rsplit('/',1)[-1]
                    if action not in ('plan','status','apply','cancel','latest'):raise ValueError('无效的 XMP 操作')
                    self.send(getattr(xmp_sync,action)(body))
                elif url.path == '/api/review/flag':
                    self.send(asset_flags.set_flags(lib, body))
                elif url.path == '/api/review/ratings':
                    self.send(set_ratings(lib,body))
                elif url.path == '/api/review/image':
                    asset_info(lib,body)
                    if not REVIEW_IMAGE_LOCK.acquire(blocking=False):
                        self.send({'error':'另一张大图正在加载，请稍后重试'},429);return
                    try:
                        a=lib.asset(body['id'])
                        with tempfile.TemporaryDirectory(prefix='photodock-view-') as directory:
                            request={k:a[k] for k in ('path','bytes','sha','kind')}
                            process=subprocess.run([sys.executable,str(BASE/'review_image.py'),directory],input=json.dumps(request),text=True,capture_output=True,timeout=20)
                            result=json.loads(process.stdout)
                            if process.returncode or 'error' in result:raise ValueError(result.get('error','无法读取大图'))
                            content=Path(directory,'display').read_bytes()
                        self.send(content,content_type=result['mime'],headers={'X-PhotoDock-Image':json.dumps(result)})
                    except subprocess.TimeoutExpired:
                        raise ValueError('大图读取超时，请检查原片磁盘连接后重试') from None
                    finally: REVIEW_IMAGE_LOCK.release()
                elif url.path == '/api/studio-draft/get':
                    if body: raise ValueError('读取草稿不接受额外参数')
                    self.send(get_draft(lib,composer.tracker if composer else None))
                elif url.path == '/api/studio-draft/save':
                    self.send(save_draft(lib,body,composer.tracker if composer else None))
                elif url.path == '/api/drafts/list':
                    self.send(named_drafts.listing(lib,body))
                elif url.path in ('/api/drafts/get','/api/drafts/create','/api/drafts/save'):
                    self.send(getattr(named_drafts,url.path.rsplit('/',1)[-1])(lib,body,composer.tracker if composer else None))
                elif url.path in ('/api/drafts/rename','/api/drafts/trash','/api/drafts/restore'):
                    self.send(named_drafts.manage(lib,url.path.rsplit('/',1)[-1],body))
                elif url.path.startswith('/api/assets/relink/'):
                    action=url.path.rsplit('/',1)[-1]
                    if action not in ('scan','status','apply','cancel'):raise ValueError('无效的原片关联操作')
                    self.send(getattr(relink,action)(body))
                elif url.path == '/api/assets/details':
                    self.send(asset_details(lib, body))
                elif url.path == '/api/assets/reveal':
                    self.send(reveal_asset(lib, body))
                elif url.path == '/api/imports/start':
                    self.send(imports.start(body))
                elif url.path == '/api/imports/control':
                    self.send(imports.control(body))
                elif url.path == '/api/reports/summary':
                    self.send(batch_report.preview(lib, body))
                elif url.path == '/api/reports/export':
                    content, mime, name = batch_report.export(lib, body)
                    self.send(content, content_type=mime,
                              headers={'Content-Disposition': 'attachment; filename="' + name + '"'})
                elif url.path == '/api/reports/verify/start':
                    self.send(verifier.start(body))
                elif url.path == '/api/reports/verify/status':
                    self.send(verifier.status(body))
                elif url.path == '/api/reports/verify/cancel':
                    self.send(verifier.cancel(body))
                elif url.path == '/api/library/db-backup':
                    self.send(lib.database_backup())
                elif url.path == '/api/retry':
                    lib.retry(); self.send({'ok': True})
                elif url.path == '/api/brush-tracks':
                    if composer is None: raise ValueError(imaging_error)
                    self.send(composer.tracker.submit(body))
                elif url.path.startswith('/api/brush-tracks/') and url.path.endswith('/cancel'):
                    if composer is None: raise ValueError(imaging_error)
                    if body: raise ValueError('取消追踪不需要额外参数')
                    self.send(composer.tracker.cancel(url.path[len('/api/brush-tracks/'):-len('/cancel')]))
                elif url.path == '/api/faces':
                    self.send(vision_faces.analyse_assets(lib, body.get('ids') if isinstance(body, dict) else None))
                elif url.path == '/api/compose':
                    if composer is None:
                        raise ValueError(imaging_error)
                    self.send({'id': composer.submit(body)})
                elif url.path.startswith('/api/jobs/') and url.path.endswith('/cancel'):
                    if composer is None:raise ValueError(imaging_error)
                    if body:raise ValueError('停止请求不接受选片或处理参数')
                    self.send(composer.cancel(url.path[len('/api/jobs/'):-len('/cancel')]))
                else:
                    self.send({'error': 'Not found'}, 404)
            except Exception as e:
                self.send({'error': str(e), 'details': getattr(e, 'details', {}) or {}}, 400)
            finally:
                if temp is not None and not received_complete:
                    temp.unlink(missing_ok=True)

    class LocalServer(ThreadingHTTPServer):
        # A page starts many local CSS/JS requests at once. Python 3.12's
        # five-connection default can reset them before handlers even run.
        request_queue_size = 128

        def server_close(self):
            xmp_auto.close()
            xmp_sync.close()
            relink.close()
            verifier.close()
            imports.close()
            if composer is not None: composer.tracker.close()
            super().server_close()
    server = LocalServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    server.imports = imports
    server.verifier = verifier
    server.relink = relink
    server.xmp_sync = xmp_sync
    server.xmp_auto = xmp_auto
    server.composer = composer
    server.desktop = DesktopRuntime(lib, receiver, server.shutdown,
                                    version=APP_VERSION, http_port=server.server_port)
    return server


def main():
    parser = argparse.ArgumentParser(description=f'PhotoDock v{APP_VERSION} · local camera inbox')
    parser.add_argument('--data', default=str(BASE / 'data'))
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--receive', action='store_true', help='Start LAN FTP receiver immediately')
    parser.add_argument('--desktop-control', action='store_true', help='Enable the local desktop lifecycle protocol')
    args = parser.parse_args()
    logging.getLogger('pyftpdlib').setLevel(logging.WARNING)
    with DataRootLease(args.data):
        _run_backend(args)


def _run_backend(args):
    lib = receiver = server = None
    try:
        lib = Library(args.data)
        receiver = Receiver(lib)
        server = make_server(lib, receiver, args.port, desktop_control=args.desktop_control)
        if args.receive:
            receiver.start()
        print(f'PhotoDock v{APP_VERSION}: http://127.0.0.1:{server.server_port}', flush=True)
        if args.desktop_control:
            server.desktop.emit(sys.stdout, 'ready', status=server.desktop.status())
            threading.Thread(target=server.desktop.serve_control, args=(sys.stdin, sys.stdout),
                             name='desktop-control', daemon=True).start()
        while True:
            try:
                server.serve_forever()
                break
            except KeyboardInterrupt:
                if not args.desktop_control or server.desktop.stop()['accepted']:
                    break
                server.desktop.emit(sys.stdout, 'response', id=None, ok=False,
                                    error='busy', status=server.desktop.status())
    finally:
        # Startup can already have recovered durable receipts and started their
        # archive worker before HTTP/FTP binding fails. Keep the data-root lease
        # until those actual workers have exited, even when cleanup also fails.
        already_failing = sys.exc_info()[0] is not None
        cleanup_errors = []
        if receiver is not None:
            try:
                receiver.stop()
            except Exception as error:
                cleanup_errors.append(error)
        if server is not None:
            try:
                server.server_close()
            except Exception as error:
                cleanup_errors.append(error)
        if lib is not None:
            result = lib.close()
            if not result['closed']:
                logging.getLogger(__name__).warning('正在等待后台任务实际退出：%s', ', '.join(result['unfinished']))
            while not result['closed']:
                result = lib.close()
        if cleanup_errors and not already_failing:
            raise cleanup_errors[0]


if __name__ == '__main__':
    main()
