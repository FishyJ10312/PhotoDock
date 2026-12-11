import ftplib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from tests.loopback_http import urlopen
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import make_server
from core import Library, ClosingError, digest
from desktop_runtime import DataRootLease, DesktopRuntime, PREFIX
from receiver import Receiver
from PIL import Image


def wait_for(test, seconds=5):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if test():
            return True
        time.sleep(.01)
    return False


class DesktopRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.lib = Library(self.root / 'data')
        self.receiver = Receiver(self.lib)
        self.stopped = threading.Event()
        self.runtime = DesktopRuntime(self.lib, self.receiver, self.stopped.set,
                                      version='test', http_port=1234)
        self.release = threading.Event()

    def tearDown(self):
        self.release.set()
        self.receiver.stop()
        self.lib.close(timeout=5)
        self.temp.cleanup()

    def test_lightweight_identity_has_no_paths_configuration_or_credentials(self):
        before = digest(self.lib.config_path)
        with patch.object(self.lib, 'rows', side_effect=AssertionError('no database reads')):
            state = self.runtime.status()
            identity = self.runtime.identity()
        self.assertFalse(state['busy'])
        self.assertEqual(len(identity['instance_id']), 32)
        self.assertEqual(len(identity['root_identity']), 64)
        encoded = json.dumps([identity, state])
        for secret in (str(self.root), self.lib.config['password'], 'username', 'config'):
            self.assertNotIn(secret, encoded)
        self.assertEqual(before, digest(self.lib.config_path))

    def test_paused_database_does_not_hide_running_import_or_scan_threads(self):
        entered = threading.Event()
        def blocked():
            entered.set()
            self.release.wait(5)
        self.lib.start_task(blocked, (), 'import:' + 'a' * 32)
        self.assertTrue(entered.wait(1))
        self.lib.start_task(blocked, (), 'import-scan:' + 'b' * 32)
        state = self.runtime.status()
        self.assertEqual(state['active_imports'], 1)
        self.assertEqual(state['active_scans'], 1)
        result = self.runtime.stop()
        self.assertFalse(result['accepted'])
        self.assertFalse(self.lib.closing)
        self.assertFalse(self.stopped.is_set())
        self.release.set()
        self.assertTrue(wait_for(lambda: not self.lib.task_threads))

    def test_composition_and_accepted_operation_block_stop_until_actual_exit(self):
        self.lib.start_task(lambda: self.release.wait(5), (), 'compose:' + 'c' * 32)
        self.assertEqual(self.runtime.status()['active_compositions'], 1)
        self.assertFalse(self.runtime.stop()['accepted'])
        self.release.set()
        self.assertTrue(wait_for(lambda: not self.lib.task_threads))
        with self.lib.operation('receive'):
            self.assertFalse(self.runtime.stop()['accepted'])
            self.assertEqual(self.runtime.status()['active_operations'], 1)
        self.assertTrue(self.runtime.stop()['accepted'])
        self.assertTrue(self.stopped.wait(1))
        with self.assertRaises(ClosingError):
            self.lib.start_task(lambda: None, (), 'late')

    def test_dequeued_archive_stays_busy_until_queue_task_done(self):
        source = self.root / 'generated.jpg'
        Image.new('RGB', (16, 16), 'red').save(source)
        entered = threading.Event()
        original = self.lib._ingest
        def blocked(rid):
            entered.set()
            self.release.wait(5)
            return original(rid)
        with patch.object(self.lib, '_ingest', side_effect=blocked):
            self.lib.enqueue(source, 'generated.jpg', 'test')
            self.assertTrue(entered.wait(1))
            self.assertEqual(self.lib.pending.qsize(), 0)
            self.assertEqual(self.runtime.status()['archive_unfinished'], 1)
            self.assertFalse(self.runtime.stop()['accepted'])
            self.release.set()
            self.assertTrue(wait_for(lambda: self.runtime.status()['archive_unfinished'] == 0))

    def test_stdin_invalid_commands_and_eof_never_stop_backend(self):
        incoming = io.StringIO('{"id":"one","command":"status"}\n'
                               '{"id":"two","command":"erase"}\n'
                               + 'x' * 17000 + '\n')
        output = io.StringIO()
        self.runtime.serve_control(incoming, output)
        rows = [json.loads(line[len(PREFIX):]) for line in output.getvalue().splitlines()]
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[0]['ok'])
        self.assertEqual(rows[1]['error'], 'invalid_command')
        self.assertEqual(rows[2]['error'], 'invalid_command')
        self.assertFalse(self.lib.closing)

    def test_ftp_idle_connection_is_distinct_from_zero_byte_transfer_and_data_socket(self):
        self.receiver.start('127.0.0.1', 0)
        ftp = ftplib.FTP()
        ftp.connect('127.0.0.1', self.receiver.server.socket.getsockname()[1])
        ftp.login(self.lib.config['username'], self.lib.config['password'])
        data = None
        try:
            self.assertTrue(wait_for(lambda: self.runtime.status()['connected_clients'] == 1))
            state = self.runtime.status()
            self.assertEqual(state['active_transfers'], 0)
            self.assertTrue(state['can_stop'])
            data = socket.create_connection(ftp.makepasv(), timeout=2)
            self.assertTrue(wait_for(lambda: self.runtime.status()['accepted_data_channels'] == 1))
            self.assertFalse(self.runtime.stop()['accepted'])
            ftp.sendcmd('STOR ZERO.JPG')
            self.assertTrue(wait_for(lambda: self.runtime.status()['active_transfers'] == 1))
            self.assertFalse(self.runtime.stop()['accepted'])
            self.assertFalse(self.lib.closing)
            data.close(); data = None
            try:
                ftp.voidresp()
            except ftplib.error_temp:
                pass
            self.assertTrue(wait_for(lambda: self.runtime.status()['active_transfers'] == 0))
            self.assertTrue(wait_for(lambda: self.runtime.status()['accepted_data_channels'] == 0))
        finally:
            if data is not None:
                data.close()
            ftp.close()

    def test_idle_ftp_stop_closes_admission_without_receiving_late_file(self):
        self.receiver.start('127.0.0.1', 0)
        ftp = ftplib.FTP()
        ftp.connect('127.0.0.1', self.receiver.server.socket.getsockname()[1])
        ftp.login(self.lib.config['username'], self.lib.config['password'])
        try:
            self.assertTrue(self.runtime.stop()['accepted'])
            self.assertTrue(wait_for(lambda: not self.receiver.running))
            self.assertEqual(self.lib.rows('SELECT count(*) n FROM receipts')[0]['n'], 0)
        finally:
            ftp.close()

    def test_stor_waiting_for_data_socket_is_already_busy(self):
        self.receiver.start('127.0.0.1', 0)
        ftp = ftplib.FTP()
        ftp.connect('127.0.0.1', self.receiver.server.socket.getsockname()[1])
        ftp.login(self.lib.config['username'], self.lib.config['password'])
        try:
            ftp.sendcmd('PASV')
            ftp.sendcmd('STOR WAIT.JPG')
            state = self.runtime.status()
            self.assertEqual(state['accepted_data_channels'], 0)
            self.assertEqual(state['active_transfers'], 1)
            self.assertFalse(self.runtime.stop()['accepted'])
            self.assertFalse(self.lib.closing)
        finally:
            ftp.close()
        self.assertTrue(wait_for(lambda: self.runtime.status()['active_transfers'] == 0))


class DesktopHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.lib = Library(Path(self.temp.name) / 'data')
        self.receiver = Receiver(self.lib)
        self.server = make_server(self.lib, self.receiver, 0, desktop_control=True)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:' + str(self.server.server_port)
        with urlopen(self.url) as response:
            self.token = response.read().decode().split('name="photodock-token" content="')[1].split('"')[0]

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(3)
        self.lib.close(timeout=5)
        self.temp.cleanup()

    def request(self, path, body=None, token=True, **headers):
        if token:
            headers['X-PhotoDock-Token'] = self.token
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data, headers,
                                         method='GET' if body is None else 'POST')
        try:
            with urlopen(request, timeout=3) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def test_get_status_is_readonly_and_get_stop_does_not_mutate(self):
        status, identity = self.request('/api/desktop/status', token=False)
        self.assertEqual(status, 200)
        self.assertEqual(identity['root_identity'], self.server.desktop.root_identity)
        self.assertNotIn(str(self.lib.root), json.dumps(identity))
        self.assertEqual(self.request('/api/desktop/stop')[0], 404)
        self.assertFalse(self.lib.closing)

    def test_stop_requires_host_token_origin_and_exact_instance(self):
        path = '/api/desktop/stop'
        body = {'expected_instance_id': self.server.desktop.instance_id}
        self.assertEqual(self.request(path, body, token=False)[0], 403)
        self.assertEqual(self.request(path, body, Host='evil.invalid')[0], 403)
        self.assertEqual(self.request(path, body, Origin='https://evil.invalid')[0], 403)
        self.assertEqual(self.request(path, {})[0], 409)
        self.assertEqual(self.request(path, {'expected_instance_id': 'previous-instance'})[0], 409)
        self.assertFalse(self.lib.closing)

    def test_busy_post_leaves_service_running_then_authenticated_stop_works(self):
        release = threading.Event()
        self.lib.start_task(lambda: release.wait(4), (), 'compose:' + 'd' * 32)
        body = {'expected_instance_id': self.server.desktop.instance_id}
        try:
            code, result = self.request('/api/desktop/stop', body)
            self.assertEqual(code, 409)
            self.assertEqual(result['error'], 'busy')
            self.assertFalse(self.lib.closing)
        finally:
            release.set()
        self.assertTrue(wait_for(lambda: not self.lib.task_threads))
        code, result = self.request('/api/desktop/stop', body)
        self.assertEqual(code, 200)
        self.assertTrue(result['accepted'])
        self.assertTrue(wait_for(lambda: not self.thread.is_alive()))

    def test_legacy_cli_server_does_not_offer_desktop_control(self):
        server = make_server(self.lib, self.receiver, 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with self.assertRaises(urllib.error.HTTPError) as error:
                urlopen('http://127.0.0.1:' + str(server.server_port) + '/api/desktop/status')
            self.assertEqual(error.exception.code, 404)
        finally:
            server.shutdown(); server.server_close(); thread.join(3)


class DataRootLeaseTests(unittest.TestCase):
    def test_same_root_rejected_before_any_second_library_write_and_lock_released(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'data'
            with DataRootLease(root):
                path = root / '.photodock-backend.lock'
                before = path.read_bytes()
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                result = subprocess.run([sys.executable, '-c',
                    'from desktop_runtime import DataRootLease;'
                    'DataRootLease(__import__("sys").argv[1]).__enter__()', str(root)],
                    cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('已有 Photo Quay', result.stderr)
                self.assertEqual(path.read_bytes(), before)
                settings = root / 'settings.json'
                settings.write_bytes(b'not-json: second startup must not parse or rewrite this')
                app = Path(__file__).resolve().parents[1] / 'app.py'
                result = subprocess.run([sys.executable, str(app), '--data', str(root), '--port', '0'],
                                        capture_output=True, text=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('已有 Photo Quay', result.stderr)
                self.assertEqual(settings.read_bytes(), b'not-json: second startup must not parse or rewrite this')
            with DataRootLease(root):
                self.assertTrue(path.is_file())

    def test_symlink_lock_is_rejected_without_touching_target(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sentinel = root / 'sentinel'
            sentinel.write_bytes(b'keep')
            (root / '.photodock-backend.lock').symlink_to(sentinel)
            with self.assertRaises(OSError):
                with DataRootLease(root):
                    pass
            self.assertEqual(sentinel.read_bytes(), b'keep')


if __name__ == '__main__':
    unittest.main()
