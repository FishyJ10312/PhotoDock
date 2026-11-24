import errno
import fcntl
import json
import http.client
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
import io
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from backup import directory_identity
from core import Library
from imaging import Composer
from app import make_server
from receiver import Receiver


class StabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.lib = Library(self.root / 'data')
        self.lib.config.update(passive_start=0, passive_end=0)
        self.release = threading.Event()

    def tearDown(self):
        self.release.set()
        self.lib.close()
        self.tmp.cleanup()

    def image(self, name='one.jpg', color='red'):
        p = self.lib.root / 'inbox' / name
        Image.new('RGB', (80, 80), color).save(p)
        return p

    def wait_for(self, fn, seconds=3):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if fn():
                return True
            time.sleep(.01)
        return False

    def stop_workers(self):
        self.lib.stop.set()
        self.lib.backup_wake.set()
        self.lib.thread.join(2)
        self.lib.backup_thread.join(2)

    def nas(self):
        p = self.root / 'nas'
        p.mkdir()
        self.lib.settings({'nas': str(p)})
        return p.resolve()

    def test_settings_probe_does_not_hold_database_lock(self):
        self.stop_workers()
        nas = self.root / 'nas'
        nas.mkdir()
        entered, queried = threading.Event(), threading.Event()
        real_dir, real_run = Path.is_dir, subprocess.run
        def slow_dir(p):
            if p == nas:
                entered.set()
                self.release.wait(2)
            return real_dir(p)
        def slow_run(args, **kwargs):
            if json.loads(kwargs.get('input', '{}')).get('action') == 'probe':
                entered.set()
                self.release.wait(2)
            return real_run(args, **kwargs)
        errors = []
        def save():
            try:
                self.lib.settings({'nas': str(nas)})
            except Exception as e:
                errors.append(e)
        with patch.object(Path, 'is_dir', slow_dir), patch('core.subprocess.run', side_effect=slow_run):
            thread = threading.Thread(target=save)
            thread.start()
            self.assertTrue(entered.wait(1))
            query = threading.Thread(target=lambda: (self.lib.rows('SELECT * FROM assets'), queried.set()))
            query.start()
            try:
                self.assertTrue(queried.wait(.2), 'NAS probe blocks state/database access')
            finally:
                self.release.set()
                thread.join(3)
                query.join(3)
        self.assertEqual(errors, [])

    def test_brand_change_never_probes_configured_nas(self):
        self.stop_workers()
        nas = self.nas()
        real_dir = Path.is_dir
        touched = []
        def record(p):
            if p == nas:
                touched.append(p)
            return real_dir(p)
        with patch.object(Path, 'is_dir', record), patch('core.subprocess.run') as runner:
            self.lib.settings({'brand': 'canon'})
        self.assertEqual(touched, [])
        runner.assert_not_called()
        self.assertEqual(self.lib.config['brand'], 'canon')

    def test_probe_timeout_does_not_change_settings(self):
        self.stop_workers()
        nas = self.root / 'nas'
        nas.mkdir()
        before = dict(self.lib.config)
        self.lib.settings_probe_timeout = .1
        real_run = subprocess.run
        def stall(args, **kwargs):
            return real_run([sys.executable, '-c', 'import time; time.sleep(3)'], **kwargs)
        start = time.monotonic()
        with patch('core.subprocess.run', side_effect=stall):
            with self.assertRaisesRegex(ValueError, '超时'):
                self.lib.settings({'nas': str(nas)})
        self.assertLess(time.monotonic() - start, 1)
        self.assertEqual(self.lib.config, before)

    def test_concurrent_settings_probe_cannot_overwrite_newer_brand(self):
        self.stop_workers()
        nas = self.root / 'nas'
        nas.mkdir()
        entered = threading.Event()
        real_run = subprocess.run
        errors = []
        def blocked(args, **kwargs):
            entered.set()
            self.release.wait(2)
            return real_run(args, **kwargs)
        def save():
            try:
                self.lib.settings({'nas': str(nas)})
            except ValueError as e:
                errors.append(str(e))
        with patch('core.subprocess.run', side_effect=blocked):
            thread = threading.Thread(target=save)
            thread.start()
            self.assertTrue(entered.wait(1))
            self.lib.settings({'brand': 'canon'})
            self.release.set()
            thread.join(3)
        self.assertEqual(self.lib.config['brand'], 'canon')
        self.assertEqual(self.lib.config['nas'], '')
        self.assertEqual(len(errors), 1)
        self.assertIn('另一操作', errors[0])

    def test_close_reports_active_ingestion_and_allows_later_completion(self):
        entered = threading.Event()
        real_ingest = self.lib._ingest
        def blocked(rid):
            entered.set()
            self.release.wait(3)
            return real_ingest(rid)
        with patch.object(self.lib, '_ingest', side_effect=blocked):
            rid = self.lib.enqueue(self.image(), 'one.jpg', 'fixture')
            self.assertTrue(entered.wait(1))
            result = self.lib.close(timeout=.05)
            self.assertFalse(result['closed'])
            self.assertIn('archive', result['unfinished'])
            self.assertTrue(self.lib.rows('SELECT * FROM receipts'))
            with self.assertRaisesRegex(RuntimeError, '关闭'):
                self.lib.enqueue(self.image('late.jpg'), 'late.jpg', 'fixture')
            self.release.set()
        self.assertTrue(self.lib.close(timeout=3)['closed'])

    def test_close_waits_for_composer_before_database_close(self):
        for name, color in [('a.jpg', 'red'), ('b.jpg', 'blue')]:
            self.lib.enqueue(self.image(name, color), name, 'fixture')
        self.assertTrue(self.wait_for(lambda: len(self.lib.rows('SELECT * FROM assets')) == 2))
        comp = Composer(self.lib)
        import imaging
        real_read = imaging.read_rgb
        entered = threading.Event()
        def blocked(*args, **kwargs):
            entered.set()
            self.release.wait(3)
            return real_read(*args, **kwargs)
        with patch('imaging.read_rgb', side_effect=blocked):
            jid = comp.submit({'ids': [a['id'] for a in self.lib.rows('SELECT * FROM assets')], 'align': False})
            self.assertTrue(entered.wait(1))
            result = self.lib.close(timeout=.05)
            self.assertFalse(result['closed'])
            self.assertTrue(any(n.startswith('compose:') for n in result['unfinished']))
            self.release.set()
            self.assertTrue(self.wait_for(lambda: not comp.busy.locked()))
        self.assertEqual(self.lib.rows('SELECT status FROM jobs WHERE id=?', (jid,))[0]['status'], 'done')
        self.assertTrue(self.lib.close(timeout=3)['closed'])

    def test_close_reports_running_backup(self):
        entered = threading.Event()
        def blocked():
            entered.set()
            self.release.wait(2)
        with patch.object(self.lib, '_backup_pending', side_effect=blocked):
            self.lib.backup_wake.set()
            self.assertTrue(entered.wait(1))
            result = self.lib.close(timeout=.05)
            self.assertFalse(result['closed'])
            self.assertIn('backup', result['unfinished'])
            self.release.set()
        self.assertTrue(self.lib.close(timeout=3)['closed'])

    def test_close_waits_for_accepted_http_body_and_rejects_new_requests(self):
        receiver = Receiver(self.lib)
        server = make_server(self.lib, receiver, 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
        late = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
        try:
            conn.request('GET', '/')
            html = conn.getresponse().read().decode()
            token = html.split('name="photodock-token" content="')[1].split('"')[0]
            body = io.BytesIO()
            Image.new('RGB', (80,80), 'red').save(body, format='JPEG')
            data = body.getvalue()
            conn.putrequest('POST', '/api/import?name=accepted.jpg')
            conn.putheader('Content-Length', len(data))
            conn.putheader('X-PhotoDock-Token', token)
            conn.endheaders()
            conn.send(data[:10])
            self.assertTrue(self.wait_for(lambda: 'HTTP request' in self.lib.operations))
            result = self.lib.close(timeout=.05)
            self.assertFalse(result['closed'])
            self.assertIn('operation:HTTP request', result['unfinished'])
            late.request('GET', '/api/state')
            response = late.getresponse()
            self.assertEqual(response.status, 503)
            self.assertTrue(json.loads(response.read())['shutdown']['closing'])
            conn.send(data[10:])
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            rid = json.loads(response.read())['id']
            self.assertTrue(self.lib.close(timeout=3)['closed'])
        finally:
            conn.close()
            late.close()
            server.shutdown()
            server.server_close()
            thread.join(3)
        self.lib = Library(self.root / 'data')
        self.assertTrue(self.wait_for(lambda: len(self.lib.rows('SELECT * FROM assets')) == 1))
        self.assertEqual(self.lib.rows('SELECT status FROM receipts WHERE id=?', (rid,))[0]['status'], 'done')

    def test_library_close_stops_registered_receiver(self):
        receiver = Receiver(self.lib)
        receiver.start('127.0.0.1', 0)
        self.assertTrue(receiver.running)
        self.assertTrue(self.lib.close(timeout=3)['closed'])
        self.assertFalse(receiver.running)
        receiver.stop()

    def test_timed_out_copy_cleans_only_its_owned_part(self):
        self.stop_workers()
        rid = self.lib.enqueue(self.image(), 'one.jpg', 'fixture')
        self.lib._ingest(rid)
        nas = self.nas()
        asset = self.lib.rows('SELECT * FROM assets')[0]
        folder = nas / asset['created'][:10]
        folder.mkdir()
        unrelated = folder / '.user-photo.part'
        unrelated.write_bytes(b'user fixture')
        self.lib.backup_timeout = .2
        script = "import sys,time;sys.path.insert(0,sys.argv[1]);import backup;backup.shutil.copyfileobj=lambda src,dst,length:(dst.write(b'partial'),dst.flush(),time.sleep(3));backup.main() if hasattr(backup,'main') else backup.copy_one(__import__('json').load(sys.stdin))"
        real_copy = self.lib._copy_process
        def stall_copy(command, request, timeout, lease):
            return real_copy([sys.executable, '-c', script, str(Path(__file__).resolve().parents[1])],
                             request, timeout, lease)
        with patch.object(self.lib, '_copy_process', side_effect=stall_copy):
            for _ in range(2):
                self.lib.backup_pending()
        self.assertEqual([p.name for p in folder.glob('*.part')], [unrelated.name])
        self.assertEqual(unrelated.read_bytes(), b'user fixture')
        self.assertTrue(Path(asset['path']).is_file())
        self.assertEqual(self.lib.rows('SELECT backup FROM assets')[0]['backup'], 'error')
        self.lib.backup_pending()
        self.assertEqual(self.lib.rows('SELECT backup FROM assets')[0]['backup'], 'done')

    def attempt(self, nas, owned=True):
        aid, token = uuid.uuid4().hex, uuid.uuid4().hex
        folder = nas / '2026-10-12'
        folder.mkdir(exist_ok=True)
        part = folder / ('.' + aid + '-' + token + '.part')
        part.write_bytes(b'owned fixture')
        st = part.stat()
        record = {'schema':'photodock-backup-attempt-v1', 'attempt':token, 'id':aid,
                  'nas':str(nas), 'identity':directory_identity(nas), 'day':'2026-10-12',
                  'temp_identity':{'device':st.st_dev,'inode':st.st_ino} if owned else None}
        records = self.lib.root / 'backup-attempts'
        records.mkdir(exist_ok=True)
        journal = records / (token + '.json')
        journal.write_text(json.dumps(record))
        return part, journal

    def test_cleanup_skips_active_attempt_and_recovers_unlocked_owned_part(self):
        self.stop_workers()
        nas = self.nas()
        part, journal = self.attempt(nas)
        with journal.open('r+') as lease:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.lib.cleanup_attempts()
            self.assertTrue(part.exists())
            self.assertTrue(journal.exists())
        self.lib.cleanup_attempts()
        self.assertFalse(part.exists())
        self.assertFalse(journal.exists())

    def test_cleanup_preserves_unproven_or_replaced_parts(self):
        self.stop_workers()
        nas = self.nas()
        part, journal = self.attempt(nas, owned=False)
        replacement, other_journal = self.attempt(nas)
        replacement.rename(replacement.with_suffix('.saved'))
        replacement.write_bytes(b'replaced user fixture')
        self.lib.cleanup_attempts()
        self.assertTrue(part.exists())
        self.assertEqual(replacement.read_bytes(), b'replaced user fixture')
        self.assertTrue(journal.exists())
        self.assertTrue(other_journal.exists())

    def test_inherited_child_lease_survives_parent_fd_close(self):
        self.stop_workers()
        nas = self.nas()
        part, journal = self.attempt(nas)
        with journal.open('r+') as lease:
            fcntl.flock(lease, fcntl.LOCK_EX|fcntl.LOCK_NB)
            child = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(3)'], pass_fds=(lease.fileno(),))
        try:
            self.lib.cleanup_attempts()
            self.assertTrue(part.exists(), 'A live inherited child still owns the lease')
        finally:
            child.kill()
            child.wait()
        self.lib.cleanup_attempts()
        self.assertFalse(part.exists())

    def test_cleanup_rejects_symlink_and_changed_target(self):
        self.stop_workers()
        nas = self.nas()
        part, journal = self.attempt(nas)
        victim = self.root / 'user-fixture.txt'
        victim.write_bytes(b'user fixture')
        part.unlink()
        part.symlink_to(victim)
        self.lib.cleanup_attempts()
        self.assertTrue(part.is_symlink())
        self.assertEqual(victim.read_bytes(), b'user fixture')
        part2, journal2 = self.attempt(nas)
        nas.rename(self.root / 'nas-original')
        nas.mkdir()
        replacement = nas / part2.parent.name
        replacement.mkdir()
        user = replacement / part2.name
        user.write_bytes(b'user replacement')
        self.lib.cleanup_attempts()
        self.assertEqual(user.read_bytes(), b'user replacement')
        self.assertTrue(journal2.exists())

    def test_copy_never_deletes_preexisting_unowned_attempt_name(self):
        self.stop_workers()
        rid = self.lib.enqueue(self.image(), 'one.jpg', 'fixture')
        self.lib._ingest(rid)
        nas = self.nas()
        part, journal = self.attempt(nas, owned=False)
        asset = self.lib.rows('SELECT * FROM assets')[0]
        request = json.loads(journal.read_text())
        request.update(source=asset['path'], sha=asset['sha'])
        from backup import copy_one
        with journal.open('r+') as lease:
            fcntl.flock(lease, fcntl.LOCK_EX|fcntl.LOCK_NB)
            request['lease_fd'] = lease.fileno()
            with self.assertRaises(FileExistsError):
                copy_one(request)
        self.assertEqual(part.read_bytes(), b'owned fixture')

    def test_legacy_running_backend_copy_protocol_still_works(self):
        self.stop_workers()
        rid = self.lib.enqueue(self.image(), 'one.jpg', 'fixture')
        self.lib._ingest(rid)
        nas = self.nas()
        asset = self.lib.rows('SELECT * FROM assets')[0]
        request = {'nas':str(nas), 'identity':directory_identity(nas), 'source':asset['path'],
                   'sha':asset['sha'], 'day':asset['created'][:10], 'id':asset['id']}
        result = subprocess.run([sys.executable,str(Path(__file__).resolve().parents[1]/'backup.py')],
                                input=json.dumps(request),text=True,capture_output=True,timeout=3)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        output = Path(json.loads(result.stdout)['path'])
        self.assertEqual(output.read_bytes(),Path(asset['path']).read_bytes())
        self.assertEqual(list(output.parent.glob('*.part')),[])

    def test_existing_verified_copy_leaves_no_false_ownership_journal(self):
        self.stop_workers()
        rid = self.lib.enqueue(self.image(), 'one.jpg', 'fixture')
        self.lib._ingest(rid)
        self.nas()
        self.lib.backup_pending()
        self.lib.execute("UPDATE assets SET backup='pending'")
        self.lib.backup_pending()
        self.assertEqual(self.lib.rows('SELECT backup FROM assets')[0]['backup'], 'done')
        self.assertEqual(list((self.lib.root/'backup-attempts').glob('*.json')), [])


if __name__ == '__main__':
    unittest.main()
