from __future__ import annotations

import shutil
import errno
import logging
import socket
import threading
import uuid
from pathlib import Path

from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.filesystems import AbstractedFS
from pyftpdlib.handlers import FTPHandler, DTPHandler
from pyftpdlib.ioloop import IOLoop, RetryError
from pyftpdlib.servers import FTPServer
from core import SUPPORTED


class Receiver:
    def __init__(self, library):
        self.library = library
        self.server = None
        self.thread = None
        self.lock = threading.RLock()
        self.lifecycle_lock = threading.Lock()
        self.clients = 0
        self.active_transfers = 0
        self.accepted_data_channels = 0
        self.stopping = threading.Event()

    @property
    def running(self):
        return bool(self.thread and self.thread.is_alive())

    def activity(self):
        """Actual connection lifetimes; a zero-byte STOR is still active."""
        with self.lock:
            return {'running': self.running, 'connected_clients': self.clients,
                    'active_transfers': self.active_transfers,
                    'accepted_data_channels': self.accepted_data_channels}

    def start(self, host='0.0.0.0', port=None):
        with self.library.operation('receiver-start'):
            with self.lifecycle_lock:
                self._start(host, port)

    def _start(self, host, port):
        with self.lock:
            if self.running:
                return
            owner = self
            lib = self.library
            cfg = dict(lib.config)
            auth = DummyAuthorizer()
            auth.add_user(cfg['username'], cfg['password'], str(lib.root / 'inbox'), perm='elwm')

            class DurableDTP(DTPHandler):
                def __init__(self, *args, **kwargs):
                    self._desktop_counted = True
                    with owner.lock:
                        owner.accepted_data_channels += 1
                    try:
                        super().__init__(*args, **kwargs)
                    except BaseException:
                        self._release_activity()
                        raise

                def _release_activity(self):
                    with owner.lock:
                        if self._desktop_counted:
                            owner.accepted_data_channels -= 1
                            self._desktop_counted = False

                def recv(self, buffer_size):
                    # The default recv turns ECONNRESET into normal EOF. Keep
                    # real socket failures on DTP's 426/incomplete path instead.
                    if not self.receive:
                        return super().recv(buffer_size)
                    try:
                        data = self.socket.recv(buffer_size)
                    except OSError as e:
                        if e.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EINTR):
                            raise RetryError from e
                        self.transfer_finished = False
                        self._resp = ('426 Data connection failed; resend the complete file.', logging.getLogger(__name__).warning)
                        self.close()
                        raise RetryError from e
                    if not data:
                        self.handle_close()
                    return data

                def handle_close(self):
                    if not self._closed and self.receive:
                        try:
                            error = self.socket.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                        except OSError:
                            error = errno.EIO
                        if error:
                            self.transfer_finished = False
                            self._resp = ('426 Data connection failed; resend the complete file.', logging.getLogger(__name__).warning)
                            return self.close()
                    return super().handle_close()

                def close(self):
                    if not self._closed and self.receive and self.transfer_finished and self.file_obj is not None:
                        try:
                            if not self.file_obj.closed:
                                self.file_obj.close()
                            # pyftpdlib sends its response in super().close().
                            # A recoverable receipt must exist before 226.
                            lib.enqueue(self.file_obj.name, Path(self.file_obj.name).name, 'FTP')
                        except Exception as e:
                            self.cmd_channel.failed_receipts.add(self.file_obj.name)
                            self.transfer_finished = False
                            self._resp = ('426 Receipt could not be committed; retry transfer.', logging.getLogger(__name__).warning)
                            lib.event('完整上传未能可靠提交，文件与日志留存：' + str(e), 'error')
                    try:
                        return super().close()
                    finally:
                        self._release_activity()

            class Handler(FTPHandler):
                # Omit REST from both dispatch and FEAT. Advertising REST STREAM
                # would invite cameras to send a suffix that we cannot join safely.
                proto_cmds = {k: v for k, v in FTPHandler.proto_cmds.items() if k != "REST"}

                def on_connect(self):
                    self.failed_receipts = set()
                    self._desktop_transfer = False
                    self._desktop_connected = False
                    with owner.lock:
                        if lib.closing:
                            self.respond('421 Application is closing; retry after restart.')
                            self.close()
                            return
                        self.session_dir = lib.root / 'inbox' / uuid.uuid4().hex
                        self.session_dir.mkdir()
                        owner.clients += 1
                        self._desktop_connected = True

                def _finish_transfer(self):
                    with owner.lock:
                        if getattr(self, '_desktop_transfer', False):
                            owner.active_transfers -= 1
                            self._desktop_transfer = False

                def on_login(self, username):
                    self.fs = AbstractedFS(str(self.session_dir), self)
                    lib.event('相机已连接：' + self.remote_ip)

                def ftp_STOR(self, file, mode='w'):
                    # Serialize STOR admission with the desktop idle-to-closing
                    # barrier; an idle control connection alone can stay open.
                    with owner.lock:
                        return self._store(file, mode)

                def _store(self, file, mode):
                    if lib.closing:
                        self.respond('421 Application is closing; retry after restart.')
                        return
                    if lib.storage_error:
                        self.respond('452 Receipt storage unavailable; retry after recovery.')
                        return
                    if Path(file).suffix.lower() not in SUPPORTED:
                        self.respond('550 Unsupported media type.')
                        return
                    if shutil.disk_usage(lib.root).free < 256 * 1024 * 1024:
                        self.respond('452 Insufficient storage space.')
                        return
                    try:
                        library_free = shutil.disk_usage(lib.config['library']).free
                    except OSError:
                        library_free = None  # Offline destinations wait in the inbox as before.
                    if library_free is not None and library_free < 256 * 1024 * 1024:
                        if not getattr(self, 'space_warned', False):
                            self.space_warned = True
                            lib.event('原片位置剩余空间不足 256 MB，已暂停接收新文件；释放空间后相机重试即可继续', 'error')
                        self.respond('452 Insufficient storage space in the photo library.')
                        return
                    # A failed complete upload must never share its physical
                    # path with the next STOR of the same camera filename.
                    transfer_dir = self.session_dir / ('transfer-' + uuid.uuid4().hex)
                    transfer_dir.mkdir()
                    physical = transfer_dir / Path(file).name
                    lib.fragments.begin(physical)
                    result = super().ftp_STOR(str(physical), mode)
                    if result is not None:
                        with owner.lock:
                            if not self._desktop_transfer:
                                owner.active_transfers += 1
                                self._desktop_transfer = True
                    return result

                def ftp_APPE(self, file):
                    self.respond('502 Append is not supported; resend the complete file.')

                def on_file_received(self, file):
                    # DurableDTP already enqueued before the successful reply.
                    try:
                        lib.fragments.finish(file)
                    finally:
                        self._finish_transfer()

                def on_incomplete_file_received(self, file):
                    lib.event('传输中断，未归档：' + Path(file).name + '；请由相机重传', 'warning')
                    try:
                        lib.fragments.finish(file, incomplete=file not in self.failed_receipts)
                    except Exception as e:
                        lib.event('断传片段保留，未加入自动清理：' + str(e), 'warning')
                    self.failed_receipts.discard(file)
                    self._finish_transfer()

                def on_disconnect(self):
                    self._finish_transfer()
                    with owner.lock:
                        if getattr(self, '_desktop_connected', False):
                            owner.clients -= 1
                            self._desktop_connected = False
                    if hasattr(self, 'session_dir'):
                        # Empty directories only: partial uploads remain available for inspection.
                        for p in sorted(self.session_dir.rglob('*'), reverse=True):
                            if p.is_dir():
                                try: p.rmdir()
                                except OSError: pass
                        try: self.session_dir.rmdir()
                        except OSError: pass

            Handler.authorizer = auth
            Handler.dtp_handler = DurableDTP
            Handler.banner = 'PhotoDock camera receiver'
            Handler.passive_ports = range(cfg['passive_start'], cfg['passive_end'] + 1)
            Handler.timeout = 120
            Handler.max_login_attempts = 3
            self.stopping.clear()
            self.server = FTPServer((host, cfg['ftp_port'] if port is None else port), Handler, ioloop=IOLoop())
            self.server.max_cons = 20
            self.server.max_cons_per_ip = 5
            def serve():
                try:
                    while not self.stopping.is_set() and not lib.closing:
                        self.server.ioloop.loop(timeout=.2, blocking=False)
                except Exception as e:
                    lib.event('接收服务异常停止：' + str(e), 'error')
                finally:
                    self.server.close_all()
            self.thread = lib.start_task(serve, (), 'receiver')
            lib.event('无线接收已开启（局域网 FTP）')

    def stop(self):
        with self.lifecycle_lock:
            self._stop()

    def _stop(self):
        # Never hold owner.lock while closing clients: disconnect callbacks need it.
        server, thread = self.server, self.thread
        self.stopping.set()
        if thread:
            thread.join(timeout=3)
        if thread and thread.is_alive():
            raise RuntimeError('接收服务尚未退出，请稍后再试')
        with self.lock:
            self.server = None
            self.thread = None
            self.clients = 0
            # on_disconnect is scheduled on the old IOLoop; close_all may close
            # it before that callback runs. Only a verified dead thread permits
            # clearing its lifetimes, never a pause request alone.
            self.active_transfers = 0
            self.accepted_data_channels = 0
