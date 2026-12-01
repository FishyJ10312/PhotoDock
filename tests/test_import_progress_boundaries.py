"""Deterministic cancellation races and retries; only generated local files."""
import hashlib
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import Library, digest
from import_service import ImportService
from tests.test_import_service import FakeSony, wait_for


class ImportProgressBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / 'generated-source'
        self.source.mkdir()
        self.body = b'GENERATED TRANSFER BOUNDARY\n' * 65536
        (self.source / 'VIDEO.MP4').write_bytes(self.body)
        self.source_hash = digest(self.source / 'VIDEO.MP4')
        self.lib = Library(self.root / 'generated-data')
        self.settings_hash = digest(self.lib.config_path)
        self.service = ImportService(self.lib, FakeSony())
        self.runner = self.service.card_runner
        self.entered = threading.Event()
        self.release = threading.Event()
        self.copy_count = 0
        self.scan_count = 0

    def tearDown(self):
        self.release.set()
        self.service.close()
        self.lib.close()
        self.temp.cleanup()

    def state(self, tid):
        return next(t for t in self.service.state()['tasks'] if t['id'] == tid)

    def scan(self):
        sid = self.service.scan({'backend': 'card', 'source': str(self.source),
                                 'scope': 'all', 'media': 'video'})['scan_id']
        wait_for(lambda: self.service.scans[sid]['status'] != 'scanning')
        self.assertEqual(self.service.scans[sid]['status'], 'ready')
        return sid

    def settled(self, tid, status):
        wait_for(lambda: not self.state(tid)['worker_active'])
        state = self.state(tid)
        self.assertEqual(state['status'], status, state)
        self.assertIsNone(state['phase'])
        self.assertIsNone(state['current_file'])
        self.assertEqual(self.service.state()['activity'], {'scans': 0, 'tasks': 0})
        self.assertFalse(self.service.progress)
        self.assertEqual(digest(self.source / 'VIDEO.MP4'), self.source_hash)
        self.assertEqual(digest(self.lib.config_path), self.settings_hash)
        self.assertEqual(list((self.lib.root / 'inbox').glob('import-*')), [])
        return state

    def half_copy(self, action, payload, cancel=None, timeout=300):
        if action != 'copy':
            self.scan_count += 1
            return self.runner(action, payload, cancel, timeout)
        self.copy_count += 1
        dest = Path(payload['destination'])
        middle = len(self.body) // 2
        with dest.open('xb') as outgoing:
            outgoing.write(self.body[:middle])
            outgoing.flush()
            self.entered.set()
            if not self.release.wait(8):
                raise TimeoutError('generated QA copy gate')
            if cancel.is_set():
                raise InterruptedError('generated QA cancelled copy')
            outgoing.write(self.body[middle:])
        return {'bytes': len(self.body), 'sha256': self.source_hash}

    def test_cancel_at_completed_rescan_cannot_become_paused_or_resumable(self):
        def scan_gate(action, payload, cancel=None, timeout=300):
            if action == 'copy':
                self.copy_count += 1
            result = self.runner(action, payload, cancel, timeout)
            if action == 'scan':
                self.scan_count += 1
                if self.scan_count == 2:
                    # A child scan has completed; cancellation can arrive
                    # before the caller next updates the durable task status.
                    self.entered.set()
                    if not self.release.wait(8):
                        raise TimeoutError('generated QA completed-scan gate')
            return result
        self.service.card_runner = scan_gate
        tid = self.service.start({'scan_id': self.scan()})['id']
        self.assertTrue(self.entered.wait(5))
        self.assertEqual(self.state(tid)['phase'], 'rescanning')
        self.service.control({'id': tid, 'action': 'cancel'})
        self.release.set()
        state = self.settled(tid, 'cancelled')
        self.assertFalse(state['can_resume'])
        self.assertEqual(self.copy_count, 0)
        self.assertEqual(self.lib.rows('SELECT * FROM assets'), [])
        with self.assertRaises(ValueError):
            self.service.control({'id': tid, 'action': 'resume'})

    def test_cancel_partial_copy_clears_progress_and_never_creates_asset(self):
        self.service.card_runner = self.half_copy
        tid = self.service.start({'scan_id': self.scan()})['id']
        self.assertTrue(self.entered.wait(5))
        wait_for(lambda: self.state(tid)['current_file']['progress'] == .5)
        self.service.control({'id': tid, 'action': 'cancel'})
        self.release.set()
        state = self.settled(tid, 'cancelled')
        self.assertEqual(state['done'] + state['duplicates'], 0)
        self.assertEqual(self.lib.rows('SELECT * FROM assets'), [])

    def after_receipt_commit(self, action):
        enqueue = self.lib.enqueue
        def committed_gate(*args, **kwargs):
            rid = enqueue(*args, **kwargs)
            wait_for(lambda: len(self.lib.rows('SELECT * FROM assets')) == 1)
            self.entered.set()
            if not self.release.wait(8):
                raise TimeoutError('generated QA committed-receipt gate')
            return rid
        with patch.object(self.lib, 'enqueue', committed_gate):
            tid = self.service.start({'scan_id': self.scan()})['id']
            self.assertTrue(self.entered.wait(5))
            self.service.control({'id': tid, 'action': action})
            self.release.set()
            state = self.settled(tid, 'cancelled' if action == 'cancel' else 'paused')
        self.assertEqual(state['done'], 1)
        asset = self.lib.rows('SELECT * FROM assets')[0]
        self.assertEqual(digest(asset['path']), self.source_hash)
        return state

    def test_cancel_after_receipt_commit_keeps_asset_and_cancelled_status(self):
        self.assertFalse(self.after_receipt_commit('cancel')['can_resume'])

    def test_pause_after_receipt_commit_keeps_asset_and_paused_status(self):
        self.assertTrue(self.after_receipt_commit('pause')['can_resume'])

    def test_failed_partial_retry_then_repeat_source_has_one_complete_asset(self):
        verified = [0]
        def fail_once(action, payload, cancel=None, timeout=300):
            if action != 'copy':
                if action == 'verify_readonly':
                    verified[0] += 1
                else:
                    self.scan_count += 1
                return self.runner(action, payload, cancel, timeout)
            self.copy_count += 1
            if self.copy_count == 1:
                Path(payload['destination']).write_bytes(self.body[:len(self.body)//2])
                self.entered.set()
                self.release.wait(8)
                raise OSError('generated copy disconnected once')
            return self.runner(action, payload, cancel, timeout)
        self.service.card_runner = fail_once
        tid = self.service.start({'scan_id': self.scan()})['id']
        self.assertTrue(self.entered.wait(5))
        wait_for(lambda: self.state(tid)['current_file']['progress'] == .5)
        self.release.set()
        state = self.settled(tid, 'paused')
        self.assertEqual((state['failed'], state['done'], state['bytes_done']), (1, 0, 0))
        self.assertEqual(self.lib.rows('SELECT * FROM assets'), [])
        self.service.control({'id': tid, 'action': 'resume'})
        state = self.settled(tid, 'done')
        self.assertEqual((state['done'], state['failed'], state['duplicates']), (1, 0, 0))
        again = self.service.start({'scan_id': self.scan()})['id']
        state = self.settled(again, 'done')
        self.assertEqual((state['done'], state['duplicates'], state['failed']), (0, 1, 0))
        self.assertEqual(self.copy_count, 2)
        self.assertEqual(verified[0], 1)
        assets = self.lib.rows('SELECT * FROM assets')
        self.assertEqual(len(assets), 1)
        self.assertEqual(digest(assets[0]['path']), self.source_hash)

    def test_full_size_bad_checksum_is_not_success_and_resume_recovers(self):
        def wrong_digest(action, payload, cancel=None, timeout=300):
            result = self.runner(action, payload, cancel, timeout)
            if action == 'copy':
                self.copy_count += 1
                if self.copy_count == 1:
                    result['sha256'] = hashlib.sha256(b'generated wrong ACK').hexdigest()
            return result
        self.service.card_runner = wrong_digest
        tid = self.service.start({'scan_id': self.scan()})['id']
        state = self.settled(tid, 'paused')
        self.assertEqual((state['done'], state['failed']), (0, 1))
        self.assertEqual(self.lib.rows('SELECT * FROM assets'), [])
        self.service.control({'id': tid, 'action': 'resume'})
        state = self.settled(tid, 'done')
        self.assertEqual((state['done'], state['failed']), (1, 0))
        self.assertEqual(len(self.lib.rows('SELECT * FROM assets')), 1)


if __name__ == '__main__':
    unittest.main()
