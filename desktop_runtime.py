"""Small local desktop protocol, independent of camera discovery and media reads.

An inherited stdin pipe is a capability of the owning desktop process. EOF is
deliberately not a quit command: a crashed menu bar must not interrupt uploads.
"""
from __future__ import annotations

import hashlib
import fcntl
import json
import os
import secrets
import stat
import threading
from pathlib import Path


PREFIX = 'PHOTODOCK_DESKTOP '


class DataRootLease:
    """Own one backend per data root before Library opens or writes anything."""
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.fd = None

    def __enter__(self):
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / '.photodock-backend.lock'
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
                raise RuntimeError('Photo Quay 后台锁文件无效，现有数据保持不变')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError('此照片库已有 Photo Quay 后台运行，请打开现有窗口') from None
            os.fchmod(fd, 0o600)
            os.ftruncate(fd, 0)
            os.write(fd, json.dumps({'product': 'PhotoDock', 'pid': os.getpid()}).encode('utf-8'))
            os.fsync(fd)
            self.fd = fd
            return self
        except BaseException:
            os.close(fd)
            raise

    def __exit__(self, *args):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        # Keep the inode: unlinking would let a third process lock a new file
        # while another process is already waiting on the old inode.


class DesktopRuntime:
    def __init__(self, library, receiver, request_shutdown, *, version, http_port):
        self.library = library
        self.receiver = receiver
        self.request_shutdown = request_shutdown
        self.version = version
        self.http_port = http_port
        self.instance_id = secrets.token_hex(16)
        self.root_identity = hashlib.sha256(str(library.root.resolve()).encode('utf-8')).hexdigest()
        self.lock = threading.RLock()
        self.output_lock = threading.Lock()
        self.phase = 'running'

    def identity(self):
        return {'protocol': 1, 'product': 'PhotoDock', 'version': self.version,
                'instance_id': self.instance_id, 'pid': os.getpid(),
                'http_port': self.http_port, 'root_identity': self.root_identity}

    def _status_locked(self, ignore_http_operations=0):
        lib = self.library
        live = [name for name, worker in lib.task_threads.items() if worker.is_alive()]
        compositions = sum(name.startswith('compose:') for name in live)
        imports = sum(name.startswith(('import:', 'import-progress:')) for name in live)
        scans = sum(name.startswith(('import-scan:', 'relink-scan:')) for name in live)
        other = sum(not name.startswith(('compose:', 'import:', 'import-progress:', 'import-scan:', 'relink-scan:'))
                    and name != 'receiver' for name in live)
        # Library.operation registration survives until its finally block, even
        # after a task's database status says paused or complete.
        operations = sum(lib.operations.values()) - min(ignore_http_operations, lib.operations.get('HTTP request', 0))
        with lib.pending.mutex:
            archive = lib.pending.unfinished_tasks
        activity = self.receiver.activity()
        reasons = []
        for code, count in (('ftp_transfers', activity['active_transfers']),
                            ('ftp_data_channels', activity['accepted_data_channels']),
                            ('compositions', compositions), ('imports', imports),
                            ('scans', scans), ('other_workers', other),
                            ('operations', operations), ('archive', archive)):
            if count:
                reasons.append(code)
        closing = lib.closing or lib.closed or self.phase != 'running'
        return {'phase': 'closed' if lib.closed else 'stopping' if closing else 'running',
                'receiver_running': activity['running'],
                'connected_clients': activity['connected_clients'],
                'active_transfers': activity['active_transfers'],
                'accepted_data_channels': activity['accepted_data_channels'],
                'active_compositions': compositions, 'active_imports': imports,
                'active_scans': scans, 'other_workers': other,
                'registered_workers': len(live),
                'archive_worker_alive': lib.thread.is_alive(),
                'backup_worker_alive': lib.backup_thread.is_alive(),
                'active_operations': operations, 'archive_unfinished': archive,
                'storage_attention': bool(lib.storage_error),
                'busy': bool(reasons), 'busy_reasons': reasons,
                'can_stop': not closing and not reasons}

    def status(self, *, ignore_http_operations=0):
        # Receiver.start takes receiver.lock before Library.lock as well.
        with self.lock, self.receiver.lock, self.library.lock:
            return self._status_locked(ignore_http_operations)

    def stop(self, *, expected_instance_id=None, ignore_http_operations=0):
        with self.lock, self.receiver.lock, self.library.lock:
            if expected_instance_id is not None and expected_instance_id != self.instance_id:
                return {'ok': False, 'accepted': False, 'error': 'instance_mismatch',
                        'status': self._status_locked(ignore_http_operations)}
            state = self._status_locked(ignore_http_operations)
            if state['phase'] != 'running':
                return {'ok': True, 'accepted': True, 'status': state}
            if state['busy']:
                return {'ok': False, 'accepted': False, 'error': 'busy', 'status': state}
            # Same lock as operation/start_task admission. New FTP connections
            # cannot pass on_connect while receiver.lock is held, and STOR also
            # refuses closing. No active transfer or worker is forcibly stopped.
            old_shutdown_status = dict(self.library.shutdown_status)
            self.library.closing = True
            self.library.shutdown_status = {'closed': False, 'closing': True, 'unfinished': []}
            self.phase = 'stopping'
            try:
                # Do not release the admission locks until thread creation has
                # succeeded. A failed start leaves a fully usable backend.
                threading.Thread(target=self.request_shutdown, name='desktop-shutdown', daemon=True).start()
            except Exception:
                self.library.closing = False
                self.library.shutdown_status = old_shutdown_status
                self.phase = 'running'
                return {'ok': False, 'accepted': False, 'error': 'shutdown_unavailable',
                        'status': self._status_locked(ignore_http_operations)}
            state = self._status_locked(ignore_http_operations)
        return {'ok': True, 'accepted': True, 'status': state}

    def emit(self, output, event, **fields):
        payload = dict(self.identity(), event=event, **fields)
        with self.output_lock:
            try:
                output.write(PREFIX + json.dumps(payload, ensure_ascii=False, allow_nan=False) + '\n')
                output.flush()
            except (BrokenPipeError, OSError, ValueError):
                # A lost host does not cancel accepted backend work.
                pass

    def serve_control(self, incoming, outgoing):
        while True:
            line = incoming.readline(16385)
            if not line:
                return
            request_id = None
            try:
                if len(line) > 16384 or not line.endswith('\n'):
                    # Consume the rest of an oversized line without growing RAM.
                    while line and not line.endswith('\n'):
                        line = incoming.readline(16385)
                    raise ValueError('invalid command')
                message = json.loads(line)
                if not isinstance(message, dict) or set(message) != {'id', 'command'}:
                    raise ValueError('invalid command')
                request_id = message['id']
                if not isinstance(request_id, str) or len(request_id) > 128:
                    request_id = None
                    raise ValueError('invalid command')
                if message['command'] == 'status':
                    result = {'ok': True, 'status': self.status()}
                elif message['command'] == 'stop':
                    result = self.stop()
                else:
                    raise ValueError('invalid command')
            except (ValueError, TypeError, KeyError):
                result = {'ok': False, 'error': 'invalid_command'}
            self.emit(outgoing, 'response', id=request_id, **result)
