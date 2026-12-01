"""Scan cadence with generated files, a real archive worker and a fake camera.

No physical camera/card/NAS is accessed. These checks distinguish source
refreshes from local receipt polling; completion still requires archive SHA.
"""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from core import Library, digest
from import_service import ImportService
from tests.test_import_service import FakeSony, image_bytes, wait_for


class TracedSony(FakeSony):
    def __init__(self):
        super().__init__()
        self.events = []

    def scan(self, *args):
        entries = super().scan(*args)
        self.events.append(('scan', self.calls))
        return entries

    def download(self, entry, *args):
        self.events.append(('download', entry['source_key'], entry['locator']['session']))
        return super().download(entry, *args)


class ImportScanCadenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.lib = Library(self.root / 'data')
        self.camera = TracedSony()
        self.service = ImportService(self.lib, self.camera)

    def tearDown(self):
        self.service.close()
        self.lib.close()
        self.temp.cleanup()

    def scan(self, **changes):
        body = {'backend': 'sony', 'source': 'usb:fake', 'scope': 'all', 'protected_only': True}
        body.update(changes)
        sid = self.service.scan(body)['scan_id']
        wait_for(lambda: self.service.scans[sid]['status'] != 'scanning')
        self.assertEqual(self.service.scans[sid]['status'], 'ready')
        return sid

    def status(self, tid):
        return self.lib.rows('SELECT status FROM import_tasks WHERE id=?', (tid,))[0]['status']

    def pause(self, tid):
        self.service.control({'id': tid, 'action': 'pause'})
        wait_for(lambda: not self.service.threads[tid].is_alive())

    def test_slow_local_archive_never_rescans_or_redownloads_camera(self):
        self.check_slow_archive('sony')

    def test_slow_local_archive_never_rescans_or_recopies_card(self):
        self.check_slow_archive('card')

    def test_card_counts_verified_archive_while_remaining_files_still_copy(self):
        source = self.root / 'generated-card'
        source.mkdir()
        from PIL import Image
        Image.new('RGB', (16, 16), 'red').save(source / 'FIRST.JPG')
        Image.new('RGB', (16, 16), 'blue').save(source / 'SECOND.JPG')
        copying_second, release = threading.Event(), threading.Event()
        worker = self.service.card_runner
        enqueue = self.lib.enqueue

        def wait_for_first_receipt(path, name, *args, **kwargs):
            receipt = enqueue(path, name, *args, **kwargs)
            if name == 'FIRST.JPG':
                self.lib.pending.join()
            return receipt

        def hold_second_copy(action, payload, *args, **kwargs):
            if action == 'copy' and payload['entry']['name'] == 'SECOND.JPG':
                copying_second.set()
                release.wait(5)
            return worker(action, payload, *args, **kwargs)

        with patch.object(self.lib, 'enqueue', wait_for_first_receipt), \
                patch.object(self.service, 'card_runner', hold_second_copy):
            sid = self.scan(backend='card', source=str(source), protected_only=False)
            tid = self.service.start({'scan_id': sid})['id']
            try:
                self.assertTrue(copying_second.wait(5))
                task = next(item for item in self.service.state()['tasks'] if item['id'] == tid)
                self.assertEqual(task['status'], 'running')
                self.assertEqual((task['done'], task['total']), (1, 2))
                self.assertEqual(task['bytes_done'], (source / 'FIRST.JPG').stat().st_size)
            finally:
                release.set()
                wait_for(lambda: self.status(tid) == 'done')

    def check_slow_archive(self, backend):
        source = self.root / 'generated-card'
        source.mkdir()
        original = source / 'TEST.JPG'
        original.write_bytes(image_bytes())
        original_hash = digest(original)
        settings_hash = digest(self.lib.config_path)
        card_scans, card_copies = [], []
        runner = self.service.card_runner

        def traced_worker(action, *args, **kwargs):
            if action == 'scan':
                card_scans.append(action)
            if action == 'copy':
                card_copies.append(action)
            return runner(action, *args, **kwargs)

        self.service.card_runner = traced_worker
        entered, release, six_polls = threading.Event(), threading.Event(), threading.Event()
        ingest = self.lib._ingest
        cycle = self.service._cycle
        polls = []

        def slow_archive(receipt_id):
            entered.set()
            if not release.wait(8):
                raise TimeoutError('generated archive gate timed out')
            return ingest(receipt_id)

        def counted_cycle(tid, cancel):
            result = cycle(tid, cancel)
            polls.append(result)
            if len(polls) == 6:
                six_polls.set()
                release.wait(8)
            return result

        with patch.object(self.lib, '_ingest', slow_archive), patch.object(self.service, '_cycle', counted_cycle):
            try:
                options = {} if backend == 'sony' else {
                    'backend': 'card', 'source': str(source), 'scope': 'date',
                    'day': '2020-07-08', 'protected_only': False,
                }
                sid = self.scan(**options)
                tid = self.service.start({'scan_id': sid})['id']
                self.assertTrue(entered.wait(5))
                self.assertTrue(six_polls.wait(5))
                scans = self.camera.calls if backend == 'sony' else len(card_scans)
                copies = self.camera.downloads if backend == 'sony' else len(card_copies)
                self.assertEqual(scans, 2, 'preview + initial freshness scan; local archive needs no source scan')
                self.assertEqual(copies, 1)
                self.assertEqual(self.service.state()['tasks'][0]['done'], 0)
                self.assertEqual(len(self.lib.rows('SELECT * FROM assets')), 0)
            finally:
                release.set()
            wait_for(lambda: self.status(tid) == 'done')
        asset = self.lib.rows('SELECT * FROM assets')[0]
        expected = self.camera.body if backend == 'sony' else original.read_bytes()
        self.assertEqual(Path(asset['path']).read_bytes(), expected)
        self.assertEqual(digest(original), original_hash)
        self.assertEqual(digest(self.lib.config_path), settings_hash)
        self.assertEqual(list((self.lib.root / 'inbox').glob('import-*')), [])

    def test_disconnect_refreshes_locator_before_retrying_download(self):
        self.camera.fail_once = True
        sid = self.scan()
        tid = self.service.start({'scan_id': sid, 'watch': True})['id']
        wait_for(lambda: self.service.state()['tasks'][0]['done'] == 1, timeout=12)
        self.pause(tid)
        self.assertEqual(self.camera.events[:5], [
            ('scan', 1), ('scan', 2), ('download', 'photo', 2),
            ('scan', 3), ('download', 'photo', 3),
        ])
        self.assertEqual(self.camera.downloads, 2)
        self.assertEqual(list((self.lib.root / 'inbox').glob('import-*')), [])
        asset = self.lib.rows('SELECT * FROM assets')[0]
        self.assertEqual(Path(asset['path']).read_bytes(), self.camera.body)

    def test_watch_polls_once_then_adds_only_new_selected_file(self):
        original_scan = self.camera.scan

        def new_shot(*args):
            entries = original_scan(*args)
            if self.camera.calls >= 3:
                added = dict(entries[1], source_key='new_photo', name='NEW.JPG', protected=True, rating=5)
                entries.append(added)
            return entries

        self.camera.scan = new_shot
        sid = self.scan(min_rating=3)
        tid = self.service.start({'scan_id': sid, 'watch': True})['id']
        wait_for(lambda: self.service.state()['tasks'][0]['done'] == 2, timeout=12)
        self.pause(tid)
        self.assertEqual(self.camera.events, [
            ('scan', 1), ('scan', 2), ('download', 'photo', 2),
            ('scan', 3), ('download', 'new_photo', 3),
        ])
        self.assertEqual(self.camera.downloads, 2)
        assets = self.lib.rows('SELECT * FROM assets')
        self.assertEqual({Path(a['path']).read_bytes() for a in assets}, {self.camera.body, self.camera.body2})

    def test_resume_refreshes_changed_selection_without_fetching_old_choice(self):
        sid = self.scan()
        # A paused durable task, with an older preview selection.
        with patch.object(self.service, '_launch'):
            tid = self.service.start({'scan_id': sid})['id']
        self.service.control({'id': tid, 'action': 'pause'})
        original_scan = self.camera.scan

        def changed_selection(*args):
            entries = original_scan(*args)
            entries[0]['protected'] = False
            entries[1]['protected'] = True
            return entries

        self.camera.scan = changed_selection
        self.service.control({'id': tid, 'action': 'resume'})
        wait_for(lambda: self.status(tid) == 'done')
        self.assertEqual([e for e in self.camera.events if e[0] == 'download'], [('download', 'unselected', 2)])
        items = self.lib.rows('SELECT source_key,status FROM import_items WHERE task_id=?', (tid,))
        self.assertEqual({i['source_key']: i['status'] for i in items}, {'photo': 'excluded', 'unselected': 'done'})
        self.assertEqual(len(self.lib.rows('SELECT * FROM assets')), 1)

    def test_preview_scan_activity_reported_without_persistent_task(self):
        entered, release = threading.Event(), threading.Event()
        original = self.camera.scan

        def blocked_scan(*args):
            entered.set()
            release.wait(5)
            return original(*args)

        self.camera.scan = blocked_scan
        try:
            sid = self.service.scan({'backend': 'sony', 'source': 'usb:fake', 'scope': 'all'})['scan_id']
            self.assertTrue(entered.wait(5))
            state = self.service.state()
            self.assertEqual(state['tasks'], [])
            self.assertEqual(state['activity'], {'scans': 1, 'tasks': 0})
        finally:
            release.set()
        wait_for(lambda: self.service.scans[sid]['status'] == 'ready' and self.service.state()['activity']['scans'] == 0)

    def test_paused_task_stays_active_until_download_worker_exits(self):
        entered, release = threading.Event(), threading.Event()
        original = self.camera.download

        def blocked_download(*args):
            entered.set()
            release.wait(5)
            return original(*args)

        self.camera.download = blocked_download
        sid = self.scan()
        try:
            tid = self.service.start({'scan_id': sid})['id']
            self.assertTrue(entered.wait(5))
            self.service.control({'id': tid, 'action': 'pause'})
            self.assertEqual(self.status(tid), 'paused')
            self.assertEqual(self.service.state()['activity'], {'scans': 0, 'tasks': 1})
        finally:
            release.set()
        wait_for(lambda: not self.service.threads[tid].is_alive())
        self.assertEqual(self.service.state()['activity'], {'scans': 0, 'tasks': 0})


if __name__ == '__main__':
    unittest.main()
