from __future__ import annotations

import hashlib
import errno
import fcntl
import json
import logging
import os
import queue
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from contextlib import contextmanager
from pathlib import Path

from PIL import Image, ImageOps
from pixels import srgb_image
from fragments import FragmentCleaner
from media_metadata import read_metadata
from raw_preview import arw_preview
import db_backup
import native_preview
from version import APP_VERSION

SUPPORTED = {'.jpg', '.jpeg', '.png', '.tif', '.tiff', '.heic', '.heif', '.arw', '.cr2', '.cr3', '.nef', '.nrw', '.raf', '.rw2', '.orf', '.dng', '.mp4', '.mov', '.crm', '.nev', '.hif'}
VIDEOS = {'.mp4', '.mov', '.crm', '.nev'}
RAWS = {'.arw', '.cr2', '.cr3', '.nef', '.nrw', '.raf', '.rw2', '.orf', '.dng'}


class ClosingError(RuntimeError):
    pass


class StorageProcessError(ValueError):
    def __init__(self, result):
        super().__init__(result.get('error', '存储操作未完成'))
        self.result = result


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def photo_capture_time(image):
    """Read capture time without treating an edit timestamp as shutter time.

    Cameras normally put DateTimeOriginal in the nested Exif IFD. Retain
    compatibility with files that place that same tag at the top level.
    Missing or malformed optional metadata must not reject decodable originals.
    """
    metadata_errors = (AttributeError, OSError, ValueError, TypeError,
                       IndexError, KeyError, SyntaxError)
    try:
        exif = image.getexif()
    except metadata_errors:
        return ''
    candidates = []
    try:
        candidates.append(exif.get_ifd(34665).get(36867))
    except metadata_errors:
        pass
    try:
        candidates.append(exif.get(36867))
    except metadata_errors:
        pass
    for value in candidates:
        if value:
            try:
                return datetime.strptime(str(value), '%Y:%m:%d %H:%M:%S').isoformat()
            except (ValueError, TypeError):
                pass
    # EXIF DateTime (306) records modification, not necessarily capture.
    # With no usable DateTimeOriginal, the caller keeps its receipt-date fallback.
    return ''


def atomic_json(path, data):
    tmp = path.with_suffix('.tmp')
    fd = os.open(tmp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    sync_directory(path.parent)


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    except OSError as e:
        if e.errno not in (errno.EINVAL, errno.ENOTSUP):
            raise
    finally:
        os.close(fd)


class Library:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        for p in ['inbox', 'spool', 'previews', 'exports', 'originals', 'backup-attempts']:
            (self.root / p).mkdir(exist_ok=True)
        self.config_path = self.root / 'settings.json'
        self.lock = threading.RLock()
        self.task_condition = threading.Condition(self.lock)
        self.local_operation = threading.local()
        self.operations = {}
        self.task_threads = {}
        self.closing = False
        self.closed = False
        self.shutdown_status = {'closed':False, 'closing':False, 'unfinished':[]}
        self.config_revision = 0
        self.settings_probe_timeout = 5
        self.cleanup_timeout = 3
        self.cleanup_errors = {}
        self.cleanup_cursor = 0
        self.backup_lock = threading.Lock()
        self.storage_error = ''
        self.database_backup_error = ''
        self.maintenance_tried = set()
        self.backup_timeout = 15
        self.config = json.loads(self.config_path.read_text()) if self.config_path.exists() else {
            'library': str(self.root / 'originals'), 'nas': '', 'ftp_port': 2121,
            'username': 'camera', 'password': secrets.token_urlsafe(18), 'brand': 'sony',
            'model': 'A7M5', 'passive_start': 30000, 'passive_end': 30009,
        }
        self.config.setdefault('nas_identity', None)
        atomic_json(self.config_path, self.config)
        db_path = self.root / 'library.sqlite3'
        startup_warnings = []
        prior_schema = None
        if db_path.is_file() and db_path.stat().st_size:
            # Before this build changes any table, keep a copy of the library
            # exactly as the previous build left it (ratings, drafts, ledgers).
            try:
                prior_schema, prior_app = db_backup.marks(db_path)
                if (prior_schema, prior_app) != (db_backup.SCHEMA_VERSION, APP_VERSION):
                    db_backup.snapshot(self.root, 'upgrade')
            except Exception as error:
                startup_warnings.append('升级前资料库备份未完成，资料库未改动的部分照常可用：' + str(error))
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
          PRAGMA journal_mode=WAL;
          CREATE TABLE IF NOT EXISTS assets (
            id TEXT PRIMARY KEY, sha TEXT UNIQUE NOT NULL, name TEXT, path TEXT,
            bytes INTEGER, created TEXT, captured TEXT, source TEXT, kind TEXT,
            preview INTEGER DEFAULT 0, backup TEXT DEFAULT 'disabled', backup_path TEXT DEFAULT '', error TEXT DEFAULT ''
          );
          CREATE TABLE IF NOT EXISTS receipts (
            id TEXT PRIMARY KEY, name TEXT, stage TEXT, source TEXT, status TEXT, error TEXT DEFAULT '', created TEXT
          );
          CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, at TEXT, level TEXT, message TEXT);
          CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, mode TEXT, status TEXT, progress REAL DEFAULT 0, params TEXT, output TEXT DEFAULT '', error TEXT DEFAULT '', created TEXT);
        ''')
        if 'archive_group' not in {r[1] for r in self.db.execute('PRAGMA table_info(assets)')}:
            self.db.execute("ALTER TABLE assets ADD COLUMN archive_group TEXT NOT NULL DEFAULT ''")
        backfill_upto = None
        if 'camera' not in {r[1] for r in self.db.execute('PRAGMA table_info(assets)')}:
            # Schema 2: shooting parameters read once at ingest (or by the
            # bounded background pass), so opening details never reads originals.
            # Only rows that existed before this column are backfilled later.
            backfill_upto = self.db.execute('SELECT coalesce(max(rowid),0) FROM assets').fetchone()[0]
            self.db.execute("ALTER TABLE assets ADD COLUMN camera TEXT NOT NULL DEFAULT ''")
        if 'metadata' not in {r[1] for r in self.db.execute('PRAGMA table_info(receipts)')}:
            self.db.execute("ALTER TABLE receipts ADD COLUMN metadata TEXT NOT NULL DEFAULT '{}'")
        self.db.execute("UPDATE receipts SET status='queued' WHERE status='processing'")
        self.db.execute("UPDATE jobs SET status='interrupted',error='应用上次退出时任务中断，可重新提交' WHERE status IN ('queued','running')")
        self.db.execute("UPDATE jobs SET status='cancelled',error='上次已请求停止，本次未恢复计算；已有导出文件保留' WHERE status='cancelling'")
        from review_workspace import initialize
        initialize(self.db)
        from xmp_backup import initialize as initialize_xmp_backups
        initialize_xmp_backups(self.db)
        from asset_flags import initialize as initialize_flags
        initialize_flags(self.db)
        from batch_report import initialize as initialize_batch_report
        initialize_batch_report(self.db)
        self.db.execute('CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        if prior_schema is not None and prior_schema > db_backup.SCHEMA_VERSION:
            startup_warnings.append('资料库由更新的 Photo Quay 版本写入；当前版本只使用已知字段，不删除新增内容')
        self.db.execute('PRAGMA user_version=%d' % max(prior_schema or 0, db_backup.SCHEMA_VERSION))
        if backfill_upto is not None:
            self.db.execute("INSERT OR IGNORE INTO app_meta VALUES('maintenance_upto',?)", (str(backfill_upto),))
        self.db.execute("INSERT INTO app_meta VALUES('last_app_version',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (APP_VERSION,))
        self.db.commit()
        for warning in startup_warnings:
            self.event(warning, 'warning')
        self._recover_receipts(recover_completed=True)
        self.pending = queue.Queue()
        self.stop = threading.Event()
        self.backup_wake = threading.Event()
        self.fragments = FragmentCleaner(self)
        for row in self.rows("SELECT id FROM receipts WHERE status='queued'"):
            self.pending.put(row['id'])
        self.thread = threading.Thread(target=self._worker, daemon=True)
        self.thread.start()
        self.backup_thread = threading.Thread(target=self._backup_worker, daemon=True)
        self.backup_thread.start()

    def rows(self, sql, params=()):
        with self.lock:
            if self.closed:
                raise ClosingError('照片库已关闭')
            return [dict(r) for r in self.db.execute(sql, params).fetchall()]

    def execute(self, sql, params=()):
        with self.lock:
            if self.closed:
                raise ClosingError('照片库已关闭')
            try:
                self.db.execute(sql, params)
                self.db.commit()
            except sqlite3.Error as e:
                self.storage_error = str(e)
                try:
                    self.db.rollback()
                except sqlite3.Error:
                    pass
                raise

    def event(self, message, level='info'):
        try:
            self.execute('INSERT INTO events(at,level,message) VALUES(?,?,?)', (datetime.now().isoformat(timespec='seconds'), level, message))
        except sqlite3.Error:
            logging.getLogger(__name__).error('%s (event database unavailable)', message)

    @contextmanager
    def operation(self, name):
        with self.lock:
            depth = getattr(self.local_operation, 'depth', 0)
            if self.closed or (self.closing and not depth):
                raise ClosingError('应用正在关闭，请等待退出后重新启动')
            self.local_operation.depth = depth + 1
            self.operations[name] = self.operations.get(name, 0) + 1
        try:
            yield
        finally:
            with self.task_condition:
                self.local_operation.depth -= 1
                self.operations[name] -= 1
                if not self.operations[name]:
                    del self.operations[name]
                self.task_condition.notify_all()

    def start_task(self, target, args, name):
        with self.lock:
            if self.closed or (self.closing and not getattr(self.local_operation, 'depth', 0)):
                raise ClosingError('应用正在关闭，不能启动新任务')
            def run():
                try:
                    target(*args)
                finally:
                    with self.task_condition:
                        self.task_threads.pop(name, None)
                        self.task_condition.notify_all()
            thread = threading.Thread(target=run, name=name, daemon=True)
            self.task_threads[name] = thread
            try:
                thread.start()
            except Exception:
                self.task_threads.pop(name, None)
                raise
            return thread

    def _copy_process(self, command, request, timeout, lease_fd):
        """Reap a stalled copy child before its temporary-file lease is released."""
        reader, writer = os.pipe()
        try:
            os.set_blocking(reader, False)
            os.set_blocking(writer, False)
            payload = json.dumps(dict(request, progress_fd=writer))
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True,
                                  pass_fds=(lease_fd, writer)) as child:
                last_progress = time.monotonic()
                try:
                    while True:
                        if self.closing:
                            raise ClosingError('应用正在退出，副本保留待重试')
                        try:
                            stdout, _ = child.communicate(input=payload, timeout=min(1, timeout))
                            return child.returncode, stdout
                        except subprocess.TimeoutExpired:
                            payload = None
                            now = time.monotonic()
                            try:
                                if os.read(reader, 65536):
                                    last_progress = now
                            except BlockingIOError:
                                pass
                            if now - last_progress >= timeout:
                                raise
                finally:
                    if child.poll() is None:
                        child.kill()
        finally:
            os.close(reader)
            os.close(writer)

    def _storage_process(self, request, timeout, lease_fd=None):
        command = [sys.executable, str(Path(__file__).with_name('backup.py'))]
        if request['action'] == 'copy' and lease_fd is not None:
            status, stdout = self._copy_process(command, request, timeout, lease_fd)
        else:
            options = {'pass_fds': (lease_fd,)} if lease_fd is not None else {}
            completed = subprocess.run(command, input=json.dumps(request), text=True,
                                       capture_output=True, timeout=timeout, **options)
            status, stdout = completed.returncode, completed.stdout
        result = json.loads(stdout)
        if not isinstance(result, dict):
            raise ValueError('存储操作返回无效结果')
        if status or 'error' in result:
            raise StorageProcessError(result)
        return result

    def settings(self, changes):
        with self.operation('settings'):
            self._settings(changes)

    def regenerate_password(self):
        """Replace the FTP password; the camera must be given the new one."""
        with self.operation('settings'), self.lock:
            cfg = dict(self.config)
            cfg['password'] = secrets.token_urlsafe(18)
            atomic_json(self.config_path, cfg)
            self.config = cfg
            self.config_revision += 1
        self.event('FTP 密码已更换；相机需填写新密码后才能继续上传')
        return cfg['password']

    def _settings(self, changes):
        with self.lock:
            cfg = dict(self.config)
            revision = self.config_revision
        for k in ('library', 'nas', 'brand', 'model'):
            if k in changes:
                cfg[k] = str(changes[k]).strip()
        if 'archive_layout' in changes:
            if changes['archive_layout'] not in ('date', 'date_media'):
                raise ValueError('归档方式须为按日期或按日期与照片／视频分类')
            cfg['archive_layout'] = changes['archive_layout']
        if 'ftp_port' in changes:
            cfg['ftp_port'] = int(changes['ftp_port'])
            if not 1024 <= cfg['ftp_port'] <= 65535 or 30000 <= cfg['ftp_port'] <= 30009:
                raise ValueError('端口须为 1024–65535，且不能占用 30000–30009 数据端口')
        paths = {k:cfg[k] for k in ('library','nas') if k in changes}
        if paths:
            try:
                cfg.update(self._storage_process({'action':'probe','root':str(self.root),'paths':paths},
                                                 self.settings_probe_timeout))
            except subprocess.TimeoutExpired as e:
                raise ValueError('存储目录探测超时，设置未保存；请确认挂载后重试') from e
        if cfg['nas']:
            a, b = Path(cfg['library']), Path(cfg['nas'])
            if a == b or a in b.parents or b in a.parents:
                raise ValueError('原片与 NAS 副本目录不能相同或相互嵌套')
        with self.lock:
            if self.config_revision != revision:
                raise ValueError('设置已被另一操作更新，请刷新后重试')
            if cfg['nas'] != self.config['nas'] or cfg['nas_identity'] != self.config.get('nas_identity'):
                self.db.execute("UPDATE assets SET backup=?,backup_path='',error=''", ('pending' if cfg['nas'] else 'disabled',))
                from xmp_backup import reset
                reset(self)
                self.db.commit()
            atomic_json(self.config_path, cfg)
            self.config = cfg
            self.config_revision += 1
        if any(key in changes for key in ('library', 'nas', 'archive_layout')):
            self.event('存储设置已保存；原片位置不迁移，NAS 副本按设置补齐')
        elif 'ftp_port' in changes:
            self.event('FTP 端口已保存；相机需使用相同端口')
        else:
            self.event('相机设置已保存')
        self.backup_wake.set()

    def _recover_receipts(self, recover_completed=False):
        # A durable sidecar bridges the filesystem move and SQLite commit.
        # Never promote unjournaled inbox fragments or unknown legacy spool files.
        for journal in (self.root / 'spool').glob('*.receipt.json'):
            try:
                entry = json.loads(journal.read_text())
                rid = entry['id']
                if journal.name != rid + '.receipt.json' or len(rid) != 32 or any(c not in '0123456789abcdef' for c in rid):
                    raise ValueError('收件恢复标识无效')
                stage = self.root / 'spool' / (rid + Path(entry['name']).suffix.lower())
                existing = self.rows('SELECT status FROM receipts WHERE id=?', (rid,))
                if existing and not (recover_completed and existing[0]['status'] in ('done','duplicate') and stage.is_file()):
                    continue
                source = stage if stage.is_file() else Path(entry['received'])
                if source != stage and self.root / 'inbox' not in source.resolve().parents:
                    raise ValueError('收件恢复路径无效')
                if source.stat().st_size != entry['bytes'] or digest(source) != entry['sha']:
                    raise ValueError('收件恢复校验失败；文件保留供检查')
                if source != stage:
                    os.replace(source, stage)
                    sync_directory(stage.parent)
                if existing:
                    self.execute("UPDATE receipts SET status='queued',error='' WHERE id=?", (rid,))
                else:
                    self.execute('INSERT INTO receipts(id,name,stage,source,status,created,metadata) VALUES(?,?,?,?,?,?,?)',
                                 (rid, entry['name'], str(stage), entry['source'], 'queued', entry['created'],
                                  json.dumps(self._import_metadata(entry.get('metadata', {})), ensure_ascii=False)))
                self._link_receipt(rid, entry['sha'], entry['bytes'])
            except (OSError, ValueError, KeyError, TypeError) as e:
                self.event('收件恢复未完成：' + journal.name + '：' + str(e), 'error')

    def _import_metadata(self, metadata):
        if not isinstance(metadata, dict):
            raise ValueError('导入元数据无效')
        result = {}
        if metadata.get('captured'):
            value = metadata['captured']
            if not isinstance(value, str) or len(value) > 80:
                raise ValueError('拍摄时间无效')
            result['captured'] = datetime.fromisoformat(value).isoformat()
        if metadata.get('date_source'):
            if not isinstance(metadata['date_source'], str) or len(metadata['date_source']) > 120:
                raise ValueError('拍摄日期来源无效')
            result['date_source'] = metadata['date_source']
        if 'layout' in metadata:
            if metadata['layout'] != 'date_media':
                raise ValueError('导入分类无效')
            result['layout'] = 'date_media'
        if 'library' in metadata:
            value = metadata['library']
            if not isinstance(value, str) or not Path(value).is_absolute():
                raise ValueError('导入目标无效')
            result['library'] = value
        return result

    def enqueue(self, path, name, source, metadata=None, source_guard=None):
        with self.operation('receive'):
            return self._enqueue(path, name, source, metadata, source_guard)

    def _enqueue(self, path, name, source, metadata=None, source_guard=None):
        if self.storage_error:
            raise ValueError('收件数据库不可写，请释放空间后重试：' + self.storage_error)
        path = Path(path)
        name = Path(str(name).replace('\\', '/')).name
        if not name or Path(name).suffix.lower() not in SUPPORTED:
            raise ValueError('不支持的文件类型')
        if not path.stat().st_size:
            raise ValueError('不能导入空文件')
        metadata = self._import_metadata(metadata or {})
        if metadata.get('library') and metadata['library'] != self.config['library']:
            raise ValueError('存储位置已改变，请重新扫描后导入')
        if source_guard is not None:
            return self._enqueue_guarded(path, name, source, metadata, source_guard)
        rid = uuid.uuid4().hex
        stage = self.root / 'spool' / (rid + Path(name).suffix.lower())
        entry = {'id': rid, 'name': name, 'received': str(path.resolve()), 'source': source,
                 'created': datetime.now().isoformat(timespec='seconds'), 'bytes': path.stat().st_size, 'sha': digest(path),
                 'metadata': metadata}
        with path.open('rb') as incoming:
            os.fsync(incoming.fileno())
        atomic_json(self.root / 'spool' / (rid + '.receipt.json'), entry)
        os.replace(path, stage)
        sync_directory(stage.parent)
        sync_directory(path.parent)
        self.execute('INSERT INTO receipts(id,name,stage,source,status,created,metadata) VALUES(?,?,?,?,?,?,?)',
                     (rid, name, str(stage), source, 'queued', entry['created'], json.dumps(metadata, ensure_ascii=False)))
        self._link_receipt(rid, entry['sha'], entry['bytes'])
        self.pending.put(rid)
        return rid

    def _enqueue_guarded(self, path, name, source, metadata, guard):
        """Anchor an owned import copy before publishing its durable receipt.

        Hard-linking within the app data filesystem avoids consuming a path
        replaced after the importer checked it. Both directory and file inode,
        expected bytes and content are checked on the newly anchored file.
        Uncertain or complete data is retained after an exception.
        """
        rid = uuid.uuid4().hex
        stage = self.root / 'spool' / (rid + Path(name).suffix.lower())
        parent_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        spool_fd = os.open(stage.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            parent = os.fstat(parent_fd)
            if [parent.st_dev, parent.st_ino] != list(guard['parent']):
                raise ValueError('接收暂存目录已变化，完整文件保留供检查')
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent_fd)
            with os.fdopen(fd, 'rb') as incoming:
                original = os.fstat(incoming.fileno())
                if [original.st_dev, original.st_ino] != list(guard['file']) or original.st_size != guard['bytes']:
                    raise ValueError('接收暂存文件已变化，完整文件保留供检查')
                os.fsync(incoming.fileno())
                os.link(path.name, stage.name, src_dir_fd=parent_fd, dst_dir_fd=spool_fd, follow_symlinks=False)
            staged = os.stat(stage.name, dir_fd=spool_fd, follow_symlinks=False)
            if (staged.st_dev, staged.st_ino) != (original.st_dev, original.st_ino) or digest(stage) != guard['sha']:
                raise ValueError('完整导入文件校验失败，副本保留供检查')
            entry = {'id': rid, 'name': name, 'received': str(path.absolute()), 'source': source,
                     'created': datetime.now().isoformat(timespec='seconds'), 'bytes': guard['bytes'],
                     'sha': guard['sha'], 'metadata': metadata}
            sync_directory(stage.parent)
            atomic_json(self.root / 'spool' / (rid + '.receipt.json'), entry)
            self.execute('INSERT INTO receipts(id,name,stage,source,status,created,metadata) VALUES(?,?,?,?,?,?,?)',
                         (rid, name, str(stage), source, 'queued', entry['created'], json.dumps(metadata, ensure_ascii=False)))
            self._link_receipt(rid, entry['sha'], entry['bytes'])
            current = os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
            if (current.st_dev, current.st_ino) == (original.st_dev, original.st_ino):
                os.unlink(path.name, dir_fd=parent_fd)
                os.fsync(parent_fd)
            self.pending.put(rid)
            return rid
        finally:
            os.close(spool_fd)
            os.close(parent_fd)

    def _link_receipt(self, rid, sha, size, asset_id=''):
        # Report linkage only. The durable receipt above is already committed,
        # so a failure here must never discard or block the received file.
        try:
            from batch_report import record_receipt
            record_receipt(self, rid, sha, size, asset_id)
        except sqlite3.Error as e:
            self.event('核对报告关联未记录：' + str(e), 'warning')

    def retry(self):
        with self.operation('retry'):
            self._retry()

    def _retry(self):
        self._recover_receipts()
        for r in self.rows("SELECT id,stage FROM receipts WHERE status IN ('error','queued','processing')"):
            if Path(r['stage']).is_file():
                self.execute("UPDATE receipts SET status='queued',error='' WHERE id=?", (r['id'],))
                self.pending.put(r['id'])
        self.execute("UPDATE assets SET backup='pending',error='' WHERE backup='error'")
        self.execute("UPDATE xmp_backups SET generation=generation+1,status='pending',checked_at=0 WHERE status='error'")
        self.storage_error = ''
        self.backup_wake.set()

    def _worker(self):
        next_cleanup = 0
        while not self.stop.is_set():
            if self.storage_error:
                self.stop.wait(.2)
                continue
            try:
                rid = self.pending.get(timeout=.5)
                try:
                    self._ingest(rid)
                except Exception as e:
                    try:
                        self.execute("UPDATE receipts SET status='error',error=? WHERE id=?", (str(e), rid))
                    except sqlite3.Error as db_error:
                        self.storage_error = str(db_error)
                    self.event('归档失败，原上传文件保留：' + str(e), 'error')
                finally:
                    self.pending.task_done()
            except queue.Empty:
                pass
            if time.monotonic() >= next_cleanup and not self.storage_error:
                try:
                    self.fragments.cleanup()
                except Exception as e:
                    self.event('断传片段清理暂未完成，文件保留待重试：' + str(e), 'warning')
                next_cleanup = time.monotonic() + 5

    def _backup_worker(self):
        while not self.stop.is_set():
            if not self.storage_error:
                try:
                    self.backup_pending()
                except Exception as e:
                    self.event('副本任务暂不可用：' + str(e), 'error')
                self._daily_database_backup()
                try:
                    self._maintenance()
                except Exception as e:
                    self.event('补充缩略图与拍摄参数暂未完成，将稍后重试：' + str(e), 'warning')
            self.backup_wake.wait(20)
            self.backup_wake.clear()

    @staticmethod
    def _camera_record(path, kind):
        if kind == 'video':
            return '{}'
        try:
            return json.dumps(read_metadata(path).get('camera') or {}, ensure_ascii=False, sort_keys=True)
        except Exception:
            return '{}'

    def _maintenance(self, limit=20):
        """Fill details older builds never recorded, a few local originals at a time.

        Originals are only read.  Each asset is tried once per run; offline
        files are skipped quietly and retried after the next start.
        """
        # Newer rows were handled at ingest; rows written by other code paths are left as they are.
        upto = self.rows("SELECT value FROM app_meta WHERE key='maintenance_upto'")
        if not upto or not upto[0]['value'].isdigit():
            return
        rows = self.rows("SELECT id,path,kind,preview,camera FROM assets WHERE rowid<=? AND (camera='' OR "
                         "(preview=0 AND (kind='video' OR lower(path) LIKE '%.heic' OR lower(path) LIKE '%.heif' OR lower(path) LIKE '%.hif'))) "
                         'ORDER BY rowid DESC LIMIT 200', (int(upto[0]['value']),))
        done = 0
        for row in rows:
            if done >= limit or self.stop.is_set():
                break
            if row['id'] in self.maintenance_tried:
                continue
            self.maintenance_tried.add(row['id'])
            path = Path(row['path'] or '')
            if not path.is_file():
                continue
            done += 1
            if row['camera'] == '':
                self.execute("UPDATE assets SET camera=? WHERE id=? AND camera=''", (self._camera_record(path, row['kind']), row['id']))
            if not row['preview'] and native_preview.supported(path):
                if native_preview.make_preview(path, self.root / 'previews' / (row['id'] + '.jpg'), self.root / 'spool'):
                    self.execute('UPDATE assets SET preview=1 WHERE id=?', (row['id'],))

    def _daily_database_backup(self):
        try:
            if db_backup.due(self.root):
                db_backup.snapshot(self.root, 'daily')
                self.database_backup_error = ''
        except Exception as error:
            message = '资料库每日备份未完成，将稍后重试：' + str(error)
            if message != self.database_backup_error:
                self.database_backup_error = message
                self.event(message, 'warning')

    def database_backup(self):
        with self.operation('database backup'):
            result = db_backup.snapshot(self.root, 'manual')
        self.event('已备份资料库数据库：' + result['name'])
        return result

    def database_backup_status(self):
        return dict(db_backup.status(self.root), error=self.database_backup_error)

    def _finish_receipt(self, rid):
        (self.root / 'spool' / (rid + '.receipt.json')).unlink(missing_ok=True)

    def _ingest(self, rid):
        r = self.rows('SELECT * FROM receipts WHERE id=?', (rid,))[0]
        if r['status'] != 'queued':
            return
        self.execute("UPDATE receipts SET status='processing' WHERE id=?", (rid,))
        src = Path(r['stage'])
        sha = digest(src)
        journal = self.root / 'spool' / (rid + '.receipt.json')
        if journal.exists():
            entry = json.loads(journal.read_text())
            if entry['sha'] != sha or entry['bytes'] != src.stat().st_size:
                raise ValueError('暂存与完整收件记录不一致，文件保留供检查')
        previous = self.rows('SELECT * FROM assets WHERE sha=?', (sha,))
        if previous:
            stored = Path(previous[0]['path'])
            try:
                intact = stored.is_file() and digest(stored) == sha
            except OSError:
                intact = False
            if intact:
                self.execute("UPDATE receipts SET status='duplicate' WHERE id=?", (rid,))
                self._link_receipt(rid, sha, previous[0]['bytes'], previous[0]['id'])
                src.unlink(missing_ok=True)
                self._finish_receipt(rid)
                self.event('跳过内容重复文件：' + r['name'])
                return
            self.event('归档原片缺失或变化，将从完整重传恢复：' + r['name'], 'warning')
        ext = src.suffix.lower()
        kind = 'raw' if ext in RAWS else 'video' if ext in VIDEOS else 'image'
        captured = ''
        aid = previous[0]['id'] if previous else uuid.uuid4().hex
        preview = 0
        # JPEG/PNG corruption is an ingestion failure. Unknown proprietary RAW is retained, not called validated.
        if ext in {'.jpg', '.jpeg', '.png', '.tif', '.tiff'}:
            with Image.open(src) as im:
                im.verify()
            with Image.open(src) as im:
                captured = photo_capture_time(im)
                try:
                    thumb = srgb_image(im, 720)
                except ValueError:
                    # A bad profile must not discard received originals.
                    thumb = ImageOps.exif_transpose(im).convert('RGB')
                    thumb.thumbnail((720,540))
                    self.event('原片已保留；色彩配置需检查：' + r['name'], 'warning')
                thumb.save(self.root / 'previews' / (aid + '.jpg'), quality=88)
                preview = 1
        elif kind == 'raw':
            if r['source'] == 'FTP':
                captured = read_metadata(src)['captured']
            try:
                try:
                    import io
                    import rawpy
                    with rawpy.imread(str(src)) as raw:
                        t = raw.extract_thumb()
                        im = Image.open(io.BytesIO(t.data)) if t.format == rawpy.ThumbFormat.JPEG else Image.fromarray(t.data)
                        thumb = im.convert('RGB')
                        thumb.thumbnail((720, 540))
                except Exception:
                    # Sony RAW HQ can embed a JPEG even when the RAW codec is unsupported.
                    thumb = arw_preview(src)
                if thumb is not None:
                    with thumb:
                        thumb.save(self.root / 'previews' / (aid + '.jpg'), quality=88)
                    preview = 1
            except Exception:
                pass  # An unavailable preview must not discard a received RAW.
        elif native_preview.supported(src):
            preview = int(native_preview.make_preview(src, self.root / 'previews' / (aid + '.jpg'), self.root / 'spool'))
        camera = self._camera_record(src, kind)
        with self.lock:
            cfg = dict(self.config)
        metadata = self._import_metadata(json.loads(r.get('metadata') or '{}'))
        captured = metadata.get('captured') or captured
        base = Path(metadata.get('library') or cfg['library'])
        if not base.is_dir():
            raise ValueError('原片目录离线；等待目录恢复后重试')
        if previous:
            # Recovery keeps the original record's date and layout. A newer
            # metadata reader must not silently move an older archive or give
            # its NAS copy a different day from the unchanged database record.
            captured = previous[0]['captured'] or ''
            day = (captured or previous[0]['created'] or r['created'])[:10]
        else:
            day = (captured or r['created'])[:10]
        group = (previous[0]['archive_group'] if previous else
                 ('Videos' if kind == 'video' else 'Photos') if (metadata.get('layout') or cfg.get('archive_layout')) == 'date_media' else '')
        folder = base / day[:4] / day
        if group:
            folder = folder / group
        folder.mkdir(parents=True, exist_ok=True)
        safe = ''.join(c for c in r['name'] if c.isprintable() and c not in '/\\')[:180]
        dest = folder / (sha[:12] + '_' + safe)
        tmp = folder / ('.' + rid + '.part')
        try:
            # This temporary name belongs to this durable receipt, not an original.
            tmp.unlink(missing_ok=True)
            with open(src, 'rb') as f, open(tmp, 'xb') as out:
                shutil.copyfileobj(f, out, 1024 * 1024)
                out.flush(); os.fsync(out.fileno())
            if digest(tmp) != sha:
                raise ValueError('落盘校验失败')
            if dest.exists() and digest(dest) != sha:
                # Preserve a changed original; recovery is a new file, never an overwrite.
                dest = folder / (sha[:12] + '_recovered_' + rid[:8] + '_' + safe)
            os.replace(tmp, dest)
            # The file contents and all newly created directory entries must
            # be synchronized before SQLite done and receipt cleanup.
            current = folder
            while True:
                sync_directory(current)
                if current == base:
                    break
                current = current.parent
        finally:
            tmp.unlink(missing_ok=True)
        self.execute('''INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,preview,backup,archive_group,camera) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                     ON CONFLICT(sha) DO UPDATE SET path=excluded.path,bytes=excluded.bytes,preview=excluded.preview,
                     backup=excluded.backup,backup_path='',error='',camera=excluded.camera ''',
                     (aid, sha, r['name'], str(dest), dest.stat().st_size, r['created'], captured, r['source'], kind, preview, 'pending' if cfg['nas'] else 'disabled', group, camera))
        self.execute("UPDATE receipts SET status='done' WHERE id=?", (rid,))
        self._link_receipt(rid, sha, dest.stat().st_size, aid)
        src.unlink(missing_ok=True)
        self._finish_receipt(rid)
        self.event('已归档：' + r['name'])
        self.backup_wake.set()

    def backup_pending(self):
        with self.operation('backup'):
            with self.backup_lock:
                self._backup_pending()

    def _backup_attempt(self,request):
        """Shared leased copy attempt for media and XMP; only owned parts cleaned."""
        lease_fd=None
        journal=self.root/'backup-attempts'/(request['attempt']+'.json')
        try:
            lease_fd=os.open(journal,os.O_CREAT|os.O_EXCL|os.O_RDWR,0o600)
            fcntl.flock(lease_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with os.fdopen(os.dup(lease_fd),'w') as f:
                json.dump(request,f);f.flush();os.fsync(f.fileno())
            sync_directory(journal.parent)
            result=self._storage_process(dict(request,lease_fd=lease_fd),self.backup_timeout,lease_fd)
            if result.get('temp_created') is False:journal.unlink(missing_ok=True)
            return result
        except Exception as e:
            if lease_fd is not None and isinstance(e,StorageProcessError) and e.result.get('temp_created') is False:
                journal.unlink(missing_ok=True)
            raise
        finally:
            if lease_fd is not None:
                try:
                    if journal.exists():self._cleanup_attempt(journal,lease_fd)
                finally:os.close(lease_fd)

    def _backup_pending(self):
        self._cleanup_attempts()
        with self.lock:
            nas = self.config['nas']
            identity = self.config.get('nas_identity')
        if not nas:
            return
        for a in self.rows("SELECT * FROM assets WHERE backup IN ('pending','error') ORDER BY created LIMIT 10"):
            try:
                token = uuid.uuid4().hex
                request = {'action':'copy','schema':'photodock-backup-attempt-v1','attempt':token,
                           'nas': nas, 'identity': identity, 'source': a['path'], 'sha': a['sha'], 'bytes': a['bytes'],
                           'day': (a['captured'] or a['created'])[:10], 'id': a['id'], 'temp_identity':None,
                           'media_group': a['archive_group']}
                result = self._backup_attempt(request)
                with self.lock:
                    if self.config['nas'] == nas and self.config.get('nas_identity') == identity:
                        self.execute("UPDATE assets SET backup='done',backup_path=?,error='' WHERE id=?", (result['path'], a['id']))
            except Exception as e:
                error = 'NAS 复制超时，保留原片并等待重试' if isinstance(e, subprocess.TimeoutExpired) else str(e)
                with self.lock:
                    if self.config['nas'] == nas and self.config.get('nas_identity') == identity:
                        self.execute("UPDATE assets SET backup='error',error=? WHERE id=?", (error, a['id']))
                        if error != a['error']:
                            self.event('NAS 副本未完成：' + error, 'warning')
            if self.stop.is_set():
                break
        from xmp_backup import cycle
        cycle(self)

    def cleanup_attempts(self):
        with self.operation('backup-cleanup'):
            with self.backup_lock:
                self._cleanup_attempts()

    def _cleanup_attempts(self):
        with self.lock:
            nas, identity = self.config['nas'], self.config.get('nas_identity')
        if not nas or not identity:
            return
        records = sorted((self.root / 'backup-attempts').glob('*.json'))
        if not records:
            return
        cursor = self.cleanup_cursor % len(records)
        batch = (records[cursor:] + records[:cursor])[:20]
        self.cleanup_cursor = (cursor + len(batch)) % len(records)
        for journal in batch:
            fd = None
            try:
                fd = os.open(journal, os.O_RDWR | os.O_NOFOLLOW)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:
                    continue  # An active parent or inherited child lease owns it.
                os.lseek(fd, 0, os.SEEK_SET)
                record = json.loads(os.read(fd, 65536))
                if not isinstance(record, dict):
                    raise ValueError('副本归属记录格式无效')
                if record.get('nas') == nas and record.get('identity') == identity:
                    self._cleanup_attempt(journal, fd)
            except (OSError, ValueError) as e:
                self._cleanup_warning(journal, e)
            finally:
                if fd is not None:
                    os.close(fd)

    def _cleanup_warning(self, journal, error):
        message = str(error)
        if self.cleanup_errors.get(str(journal)) != message:
            self.cleanup_errors[str(journal)] = message
            self.event('副本临时文件保留待检查：' + journal.name + '：' + message, 'warning')

    def _cleanup_attempt(self, journal, fd):
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            record = json.loads(os.read(fd, 65536))
            if not isinstance(record, dict):
                raise ValueError('副本归属记录格式无效')
            if journal.name != record.get('attempt','') + '.json':
                raise ValueError('副本归属记录名称不匹配')
            if record.get('temp_identity') is None:
                raise ValueError('没有临时文件归属证明，保留记录且不探测 NAS')
            record['action'] = 'cleanup'
            result = self._storage_process(record, self.cleanup_timeout, fd)
            if result.get('cleaned'):
                journal.unlink()
                self.cleanup_errors.pop(str(journal), None)
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as e:
            self._cleanup_warning(journal, e)

    def asset(self, aid):
        rows = self.rows('SELECT * FROM assets WHERE id=?', (aid,))
        if not rows:
            raise ValueError('照片不存在')
        return rows[0]

    def close(self, timeout=30):
        deadline = time.monotonic() + max(0, timeout)
        with self.task_condition:
            self.closing = True
            self.stop.set()
            self.backup_wake.set()
            while not self.closed:
                unfinished = (['archive'] if self.thread.is_alive() else []) + (['backup'] if self.backup_thread.is_alive() else [])
                unfinished += list(self.task_threads) + ['operation:'+n for n in self.operations]
                self.shutdown_status = {'closed':False,'closing':True,'unfinished':unfinished}
                if not unfinished:
                    self.db.close()
                    self.closed = True
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return dict(self.shutdown_status)
                self.task_condition.wait(min(.05, remaining))
            self.shutdown_status = {'closed':True,'closing':True,'unfinished':[]}
            return dict(self.shutdown_status)
