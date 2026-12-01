"""Failure-path regressions, isolated from the live PhotoDock library."""
import contextlib
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
from core import Library
from desktop_runtime import DataRootLease, DesktopRuntime
from receiver import Receiver
from PIL import Image


def wait_for(test, seconds=4):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if test():
            return True
        time.sleep(.01)
    return False


class DesktopFailurePathTests(unittest.TestCase):
    def _occupied_startup_waits_for_archive(self, transport):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'data'
            source = Path(temp) / 'generated.jpg'
            Image.new('RGB', (24, 20), 'blue').save(source)
            entered, release = threading.Event(), threading.Event()
            libraries, failures, servers = [], [], []
            serving = threading.Event()
            occupied = socket.socket()
            occupied.bind(('127.0.0.1', 0))
            occupied.listen(1)
            port = occupied.getsockname()[1]

            def factory(data):
                lib = Library(data)
                libraries.append(lib)
                original = lib._ingest
                def blocked(rid):
                    entered.set()
                    release.wait(8)
                    return original(rid)
                lib._ingest = blocked
                lib.enqueue(source, 'generated.jpg', 'generated startup failure')
                if not entered.wait(2):
                    raise AssertionError('archive did not start')
                return lib

            argv = ['app.py', '--data', str(root), '--port', str(port if transport == 'http' else 0), '--desktop-control']
            if transport == 'ftp':
                argv.append('--receive')
            original_start = Receiver.start
            def explicit_occupied_ftp(receiver, *args, **kwargs):
                return original_start(receiver, '127.0.0.1', port)
            original_make_server = app.make_server
            def tracked_server(*args, **kwargs):
                server = original_make_server(*args, **kwargs)
                original_serve = server.serve_forever
                def serve(*serve_args, **serve_kwargs):
                    serving.set()
                    return original_serve(*serve_args, **serve_kwargs)
                server.serve_forever = serve
                servers.append(server)
                return server
            def launch():
                try:
                    app.main()
                except Exception as error:
                    failures.append(error)
            with contextlib.ExitStack() as patches:
                patches.enter_context(patch.object(app, 'Library', side_effect=factory))
                patches.enter_context(patch.object(app, 'make_server', side_effect=tracked_server))
                patches.enter_context(patch.object(sys, 'argv', argv))
                if transport == 'ftp':
                    patches.enter_context(patch.object(Receiver, 'start', explicit_occupied_ftp))
                thread = threading.Thread(target=launch)
                thread.start()
                try:
                    self.assertTrue(entered.wait(2))
                    self.assertTrue(wait_for(lambda: libraries[0].closing or not thread.is_alive()))
                    self.assertTrue(thread.is_alive(), 'startup failure released a live archive worker')
                    self.assertFalse(libraries[0].closed)
                    with self.assertRaises(RuntimeError):
                        with DataRootLease(root):
                            pass
                finally:
                    release.set()
                    if serving.is_set() and thread.is_alive():
                        for server in servers:
                            server.shutdown()
                    thread.join(8)
                    occupied.close()
                    for lib in libraries:
                        lib.close(timeout=5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(len(failures), 1)
            self.assertIsInstance(failures[0], OSError)
            self.assertTrue(libraries[0].closed)
            with DataRootLease(root):
                pass

    def test_occupied_http_port_drains_archive_before_releasing_data_root(self):
        self._occupied_startup_waits_for_archive('http')

    def test_occupied_ftp_port_drains_archive_before_releasing_data_root(self):
        self._occupied_startup_waits_for_archive('ftp')

    def test_shutdown_thread_start_failure_restores_running_admission(self):
        with tempfile.TemporaryDirectory() as temp:
            lib = Library(Path(temp) / 'data')
            receiver = Receiver(lib)
            stopped = threading.Event()
            runtime = DesktopRuntime(lib, receiver, stopped.set, version='test', http_port=1)
            original = dict(lib.shutdown_status)
            try:
                with patch('desktop_runtime.threading.Thread.start', side_effect=RuntimeError('cannot create thread')):
                    result = runtime.stop()
                self.assertFalse(result['accepted'])
                self.assertEqual(result['error'], 'shutdown_unavailable')
                self.assertFalse(lib.closing)
                self.assertEqual(lib.shutdown_status, original)
                self.assertEqual(runtime.phase, 'running')
                self.assertFalse(stopped.is_set())
                with lib.operation('accepted after failed stop'):
                    pass
                self.assertTrue(runtime.stop()['accepted'])
                self.assertTrue(stopped.wait(1))
            finally:
                lib.close(timeout=5)

    def test_receiver_pause_clears_only_dead_queued_transfer_lifetimes(self):
        import ftplib
        with tempfile.TemporaryDirectory() as temp:
            lib = Library(Path(temp) / 'data')
            receiver = Receiver(lib)
            ftp = ftplib.FTP()
            try:
                receiver.start('127.0.0.1', 0)
                ftp.connect('127.0.0.1', receiver.server.socket.getsockname()[1])
                ftp.login(lib.config['username'], lib.config['password'])
                ftp.sendcmd('PASV')
                ftp.sendcmd('STOR WAIT.JPG')
                self.assertEqual(receiver.activity()['active_transfers'], 1)
                receiver.stop()
                self.assertFalse(receiver.running)
                self.assertEqual(receiver.activity()['active_transfers'], 0)
                self.assertEqual(receiver.activity()['accepted_data_channels'], 0)
                runtime = DesktopRuntime(lib, receiver, lambda: None, version='test', http_port=1)
                self.assertTrue(runtime.status()['can_stop'])
            finally:
                ftp.close()
                receiver.stop()
                lib.close(timeout=5)

    def test_receiver_restart_cannot_cross_an_old_stop_join(self):
        with tempfile.TemporaryDirectory() as temp:
            lib = Library(Path(temp) / 'data')
            receiver = Receiver(lib)
            joining, release, restarted = threading.Event(), threading.Event(), threading.Event()
            class OldThread:
                def is_alive(self):
                    return False
                def join(self, timeout=None):
                    joining.set()
                    release.wait(4)
            receiver.thread = OldThread()
            stopping = threading.Thread(target=receiver.stop)
            starting = threading.Thread(target=lambda: receiver.start('127.0.0.1', 0))
            with patch.object(receiver, '_start', side_effect=lambda *args: restarted.set()):
                stopping.start()
                try:
                    self.assertTrue(joining.wait(1))
                    starting.start()
                    self.assertTrue(wait_for(lambda: lib.operations.get('receiver-start') == 1))
                    self.assertFalse(restarted.is_set(), 'restart crossed the old stop/reset boundary')
                finally:
                    release.set()
                    stopping.join(3)
                    if starting.ident is not None:
                        starting.join(3)
                    lib.close(timeout=5)
            self.assertTrue(restarted.is_set())


if __name__ == '__main__':
    unittest.main()
