import errno
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from core import Library


def jpeg(color):
    out = io.BytesIO()
    Image.new('RGB', (80, 60), color).save(out, 'JPEG')
    return out.getvalue()


class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.lib = Library(self.root / 'data')

    def tearDown(self):
        self.lib.close()
        self.tmp.cleanup()

    def wait_for(self, fn, seconds=3):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if fn():
                return True
            time.sleep(.02)
        return bool(fn())

    def enqueue(self, color='red'):
        p = self.lib.root / 'inbox' / ('test-' + str(time.time_ns()) + '.jpg')
        p.write_bytes(jpeg(color))
        return self.lib.enqueue(p, p.name, 'reliability test')

    def stop_workers(self):
        self.lib.stop.set()
        self.lib.thread.join(timeout=3)
        if hasattr(self.lib, 'backup_wake'):
            self.lib.backup_wake.set()
            self.lib.backup_thread.join(timeout=3)

    def test_failed_receipt_insert_recovers_after_application_restart(self):
        original = self.lib.execute
        def fail_receipt(sql, params=()):
            if sql.startswith('INSERT INTO receipts'):
                raise sqlite3.OperationalError('injected database disk is full')
            return original(sql, params)
        with patch.object(self.lib, 'execute', side_effect=fail_receipt):
            with self.assertRaises(sqlite3.OperationalError):
                self.enqueue()
        self.assertEqual(len(list((self.lib.root / 'spool').glob('*.jpg'))), 1)
        self.lib.close()
        self.lib = Library(self.root / 'data')
        self.assertTrue(self.wait_for(lambda: len(self.lib.rows('SELECT * FROM assets')) == 1),
                        'Complete received bytes must regain a durable receipt after restart')

    def test_failed_error_write_does_not_kill_worker_and_retry_recovers(self):
        original = self.lib.execute
        def fail_error_write(sql, params=()):
            if sql.startswith("UPDATE receipts SET status='error'"):
                raise sqlite3.OperationalError('injected error-status write failure')
            return original(sql, params)
        with patch.object(self.lib, '_ingest', side_effect=OSError(errno.ENOSPC, 'injected disk full')):
            with patch.object(self.lib, 'execute', side_effect=fail_error_write):
                self.enqueue()
                self.assertTrue(self.wait_for(lambda: not self.lib.thread.is_alive() or
                                              bool(getattr(self.lib, 'storage_error', ''))))
                self.assertTrue(self.lib.thread.is_alive(), 'Error reporting must not kill the worker')
        self.lib.retry()
        self.assertTrue(self.wait_for(lambda: len(self.lib.rows('SELECT * FROM assets')) == 1))

    def test_same_path_replacement_is_not_a_verified_nas_copy(self):
        self.stop_workers()
        rid = self.enqueue()
        self.lib._ingest(rid)
        nas = self.root / 'nas'
        nas.mkdir()
        self.lib.settings({'nas': str(nas)})
        nas.rename(self.root / 'original-nas')
        nas.mkdir()
        self.lib.backup_pending()
        asset = self.lib.rows('SELECT * FROM assets')[0]
        self.assertEqual(asset['backup'], 'error')
        self.assertTrue(Path(asset['path']).is_file())
        self.assertEqual(list(nas.iterdir()), [], 'A substituted destination must remain untouched')

    def test_blocked_backup_does_not_block_new_local_archive(self):
        entered, release = threading.Event(), threading.Event()
        original = self.lib.backup_pending
        def blocked_backup():
            entered.set()
            release.wait(5)
            return original()
        nas = self.root / 'nas'
        nas.mkdir()
        try:
            with patch.object(self.lib, 'backup_pending', side_effect=blocked_backup):
                self.lib.settings({'nas': str(nas)})
                self.enqueue('red')
                self.assertTrue(entered.wait(2), 'Backup fault injection did not run')
                self.enqueue('blue')
                self.assertTrue(self.wait_for(lambda: len(self.lib.rows('SELECT * FROM assets')) == 2),
                                'NAS wait must not hold the local ingestion queue')
        finally:
            release.set()

    def test_backup_timeout_is_retryable_and_preserves_original(self):
        self.stop_workers()
        rid = self.enqueue()
        self.lib._ingest(rid)
        nas = self.root / 'nas'
        nas.mkdir()
        self.lib.settings({'nas': str(nas)})
        self.lib.backup_timeout = .2
        real_copy = self.lib._copy_process
        def stalled_child(command, request, timeout, lease):
            return real_copy([sys.executable, '-c', 'import time; time.sleep(5)'],
                             request, timeout, lease)
        before = time.monotonic()
        with patch.object(self.lib, '_copy_process', side_effect=stalled_child):
            self.lib.backup_pending()
        self.assertLess(time.monotonic() - before, 2)
        asset = self.lib.rows('SELECT * FROM assets')[0]
        self.assertEqual(asset['backup'], 'error')
        self.assertTrue(Path(asset['path']).is_file())
        self.lib.backup_pending()
        self.assertEqual(self.lib.rows('SELECT * FROM assets')[0]['backup'], 'done')

    def test_restart_recovers_journal_before_spool_move(self):
        real_replace = os.replace
        def fail_move(source, destination):
            if Path(destination).parent == self.lib.root / 'spool' and str(destination).endswith('.jpg'):
                raise OSError(errno.EIO, 'injected interrupted handoff')
            return real_replace(source, destination)
        with patch('core.os.replace', side_effect=fail_move):
            with self.assertRaises(OSError):
                self.enqueue()
        self.lib.close()
        self.lib = Library(self.root / 'data')
        self.assertTrue(self.wait_for(lambda: len(self.lib.rows('SELECT * FROM assets')) == 1))

    def test_restart_retains_mismatched_spool_without_archiving_it(self):
        original = self.lib.execute
        def fail_receipt(sql, params=()):
            if sql.startswith('INSERT INTO receipts'):
                raise sqlite3.OperationalError('injected receipt failure')
            return original(sql, params)
        with patch.object(self.lib, 'execute', side_effect=fail_receipt):
            with self.assertRaises(sqlite3.OperationalError):
                self.enqueue()
        stage = next((self.lib.root / 'spool').glob('*.jpg'))
        stage.write_bytes(b'changed after completed transfer')
        self.lib.close()
        self.lib = Library(self.root / 'data')
        self.assertEqual(self.lib.rows('SELECT * FROM assets'), [])
        self.assertTrue(stage.exists())
        self.assertTrue(list((self.lib.root / 'spool').glob('*.receipt.json')))

    def test_application_restart_recovers_processing_receipt_and_stale_part(self):
        self.stop_workers()
        rid = self.enqueue()
        self.lib.execute("UPDATE receipts SET status='processing' WHERE id=?", (rid,))
        entry = json.loads((self.lib.root / 'spool' / (rid + '.receipt.json')).read_text())
        folder = Path(self.lib.config['library']) / entry['created'][:4] / entry['created'][:10]
        folder.mkdir(parents=True)
        (folder / ('.' + rid + '.part')).write_bytes(b'interrupted copy')
        self.lib.close()
        self.lib = Library(self.root / 'data')
        self.assertTrue(self.wait_for(lambda: len(self.lib.rows('SELECT * FROM assets')) == 1))
        self.assertEqual(self.lib.rows('SELECT status FROM receipts')[0]['status'], 'done')
        self.assertEqual(list(folder.glob('*.part')), [])
