"""Selection regressions with generated files and an isolated fake SDK.

No camera, mounted card, private photographs, production data or NAS is used.
RAW fixtures contain TIFF metadata only; opaque MP4 bytes are not real video.
"""
import base64
import copy
import hashlib
import io
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from app import make_server
from core import Library, digest
from import_service import ImportService
from receiver import Receiver


CAPTURE_DAY = '2020-07-08'
PRIVATE_AUTH = 'GENERATED_AUTH_MUST_NOT_PERSIST'
PRIVATE_LOCATOR = 'GENERATED_PRIVATE_LOCATOR'
SAFE_ENTRY_FIELDS = {'source_key', 'selection_index', 'name', 'kind', 'bytes',
                     'captured', 'rating', 'protected', 'slot'}


def wait_for(predicate, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError('generated selection task did not reach expected state')


def key(value):
    return 'sony:' + hashlib.sha256(value.encode()).hexdigest()


def image_bytes(color='red', captured=CAPTURE_DAY):
    exif = Image.Exif()
    if captured:
        exif[34665] = {36867: captured.replace('-', ':') + ' 12:13:14'}
    output = io.BytesIO()
    Image.new('RGB', (80, 60), color).save(output, 'JPEG', exif=exif.tobytes())
    return output.getvalue()


def raw_metadata_bytes():
    exif = Image.Exif()
    exif[34665] = {36867: '2020:07:08 12:13:14'}
    return exif.tobytes()[6:]


def selection(total, indices):
    encoded = bytearray((total + 7) // 8)
    for index in indices:
        encoded[index >> 3] |= 1 << (index % 8)
    return {'mode': 'fixed', 'total': total,
            'bits': base64.b64encode(encoded).decode('ascii')}


def tree_hashes(root):
    return {str(path.relative_to(root)): digest(path)
            for path in root.rglob('*') if path.is_file() and not path.is_symlink()}


class FastCancel(threading.Event):
    """Only replaces this service instance's watch timer; real workers still run."""
    def wait(self, timeout=None):
        return super().wait(None if timeout is None else min(timeout, .02))


class GeneratedSony:
    def __init__(self):
        self.catalog = []
        self.bodies = {}
        self.calls = 0
        self.downloads = []
        self.on_scan = None
        self.add('photo', 'PHOTO.JPG', image_bytes(), kind='photo')
        self.add('raw', 'PHOTO.ARW', raw_metadata_bytes(), kind='photo')
        self.add('video', 'C0001.MP4', b'GENERATED OPAQUE MP4 TRANSPORT FIXTURE', kind='video')

    def add(self, logical, name, body, kind='photo', slot=1, captured=None, protected=True, rating=4):
        captured = captured if captured is not None else CAPTURE_DAY + 'T12:13:14'
        entry = {'source_key': key(logical), 'name': name, 'bytes': len(body),
                 'captured': captured, 'date_source': 'generated.camera_local',
                 'kind': kind, 'slot': slot, 'protected': protected, 'rating': rating,
                 'device_id': 'usb:selection-fixture',
                 'locator': {'logical': logical, 'path': PRIVATE_LOCATOR + '/' + logical,
                             'session': 0, 'slot': slot}}
        self.catalog.append(entry)
        self.bodies[logical] = body
        return entry

    def available(self):
        return {'available': True}

    def discover(self):
        return []

    def scan(self, device, auth, cancel):
        self.calls += 1
        if self.on_scan is not None:
            self.on_scan(self)
        entries = copy.deepcopy(self.catalog)
        for entry in entries:
            entry['locator']['session'] = self.calls
        return entries

    def download(self, entry, destination, auth, cancel):
        if cancel.is_set():
            raise InterruptedError('generated cancelled download')
        logical = entry['locator']['logical']
        self.downloads.append((logical, entry['slot'], entry['locator']['session']))
        destination.write_bytes(self.bodies[logical])
        return {'path': str(destination), 'bytes': len(self.bodies[logical]),
                'sha256': digest(destination), 'complete': True}


class SelectionFixtures(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.lib = Library(self.root / 'data')
        self.camera = GeneratedSony()
        self.service = ImportService(self.lib, self.camera)

    def tearDown(self):
        self.service.close()
        self.lib.close()
        self.temp.cleanup()

    def scan(self, **changes):
        body = {'backend': 'sony', 'source': 'usb:selection-fixture', 'scope': 'all',
                'auth': {'username': 'generated', 'password': PRIVATE_AUTH, 'fingerprint': 'generated-verified'}}
        body.update(changes)
        sid = self.service.scan(body)['scan_id']
        wait_for(lambda: self.service.scans[sid]['status'] != 'scanning')
        self.assertEqual(self.service.scans[sid]['status'], 'ready', self.service.scans[sid])
        return sid

    def task(self, tid):
        return self.lib.rows('SELECT * FROM import_tasks WHERE id=?', (tid,))[0]

    def public_task(self, tid):
        return next(task for task in self.service.state()['tasks'] if task['id'] == tid)

    def wait_done(self, tid):
        wait_for(lambda: self.task(tid)['status'] == 'done')

    def queued_fixed_task(self, sid, indices):
        with patch.object(self.service, '_launch'):
            return self.service.start({'scan_id': sid,
                'selection': selection(len(self.service.scans[sid]['entries']), indices)})['id']

    def fast_watch(self):
        launch = self.service._launch
        def wrapped(tid):
            with patch('import_service.threading.Event', FastCancel):
                return launch(tid)
        return patch.object(self.service, '_launch', wrapped)

    def pause(self, tid):
        self.service.control({'id': tid, 'action': 'pause'})
        wait_for(lambda: not self.service.threads[tid].is_alive())


class ImportSelectionBackendTests(SelectionFixtures):
    def test_media_filter_photo_includes_raw_and_video_is_separate(self):
        for media, expected in [('photo', {'PHOTO.JPG', 'PHOTO.ARW'}), ('video', {'C0001.MP4'}),
                                ('all', {'PHOTO.JPG', 'PHOTO.ARW', 'C0001.MP4'})]:
            with self.subTest(media=media):
                sid = self.scan(media=media)
                page = self.service.entries({'scan_id': sid})
                self.assertEqual({entry['name'] for entry in page['entries']}, expected)
                self.assertEqual(page['summary']['total'], len(expected))
                self.assertEqual(page['summary']['source_total'], 3)
        sid = self.scan()
        self.assertEqual(self.service.entries({'scan_id': sid})['total'], 3)
        for invalid in ('jpeg', '', None, True, ['photo']):
            with self.assertRaises(ValueError):
                self.service.scan({'backend': 'sony', 'source': 'usb:selection-fixture', 'scope': 'all', 'media': invalid})

    def test_real_generated_card_media_and_date_intersection_preserves_sources(self):
        source = self.root / 'generated-card'
        source.mkdir()
        (source / 'TODAY.JPG').write_bytes(image_bytes())
        (source / 'TODAY.ARW').write_bytes(raw_metadata_bytes())
        (source / 'OLD.JPG').write_bytes(image_bytes('green', '2020-07-07'))
        (source / 'UNKNOWN.JPG').write_bytes(image_bytes('blue', None))
        (source / 'C0001.MP4').write_bytes(b'GENERATED OPAQUE VIDEO TRANSPORT FIXTURE')
        (source / 'C0001M01.XML').write_text('<NonRealTimeMeta xmlns="urn:schemas-professionalDisc:nonRealTimeMeta:ver.2.00"><CreationDate value="2020-07-08T00:10:11+11:00"/></NonRealTimeMeta>')
        before = tree_hashes(source)
        settings_hash = digest(self.lib.config_path)
        for media, expected in [('photo', {'TODAY.JPG', 'TODAY.ARW'}), ('video', {'C0001.MP4'})]:
            sid = self.scan(backend='card', source=str(source), scope='date', day=CAPTURE_DAY, media=media, auth={})
            page = self.service.entries({'scan_id': sid})
            self.assertEqual({entry['name'] for entry in page['entries']}, expected)
            self.assertEqual(page['summary']['unknown'], 1 if media == 'photo' else 0)
            chosen = selection(page['total'], [0])
            tid = self.service.start({'scan_id': sid, 'selection': chosen})['id']
            self.wait_done(tid)
        assets = self.lib.rows('SELECT name,path FROM assets')
        self.assertEqual(len(assets), 2)
        for asset in assets:
            group = 'Videos' if asset['name'].endswith('.MP4') else 'Photos'
            self.assertEqual(Path(asset['path']).parent,
                             Path(self.lib.config['library']) / '2020' / CAPTURE_DAY / group)
            self.assertEqual(Path(asset['path']).read_bytes(), (source / asset['name']).read_bytes())
        self.assertEqual(tree_hashes(source), before)
        self.assertEqual(digest(self.lib.config_path), settings_hash)

    def test_pagination_reaches_all_205_items_with_stable_safe_indices(self):
        self.camera.catalog = []
        self.camera.bodies = {}
        for index in range(205):
            self.camera.add('page-' + str(index), 'P%05d.JPG' % index, image_bytes())
        sid = self.scan()
        pages = [self.service.entries({'scan_id': sid, 'page': page, 'page_size': 100}) for page in range(3)]
        self.assertEqual([len(page['entries']) for page in pages], [100, 100, 5])
        entries = [entry for page in pages for entry in page['entries']]
        self.assertEqual([entry['selection_index'] for entry in entries], list(range(205)))
        self.assertEqual(len({entry['source_key'] for entry in entries}), 205)
        for entry in entries:
            self.assertLessEqual(set(entry), SAFE_ENTRY_FIELDS)
            self.assertIn('source_key', entry)
        public = self.service.state()
        self.assertEqual(len(public['scans'][-1]['entries']), 200)
        serialized = json.dumps([pages, public])
        self.assertNotIn(PRIVATE_LOCATOR, serialized)
        self.assertNotIn(PRIVATE_AUTH, serialized)
        self.camera.catalog.reverse()
        self.assertEqual(self.service.entries({'scan_id': sid, 'page': 2})['entries'], pages[2]['entries'])

    def test_invalid_page_scan_and_expired_scan_are_rejected(self):
        sid = self.scan()
        for values in [{'page': -1}, {'page': True}, {'page': 1.5}, {'page': 1},
                       {'page_size': 0}, {'page_size': 101}, {'page_size': True},
                       {'scan_id': uuid.uuid4().hex}, {'scan_id': '../bad'}]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.service.entries(dict(scan_id=sid, **values) if 'scan_id' not in values else values)
        self.service.scans[sid]['status'] = 'error'
        with self.assertRaises(ValueError):
            self.service.start({'scan_id': sid, 'selection': selection(3, [0])})

    def test_strict_fixed_bitset_rejects_bad_base64_padding_total_and_empty(self):
        sid = self.scan()
        invalid = [None, 'all', {}, {'mode': 'unknown'}, {'mode': 'all', 'extra': True},
                   {'mode': 'fixed', 'total': 4, 'bits': 'AQ=='},
                   {'mode': 'fixed', 'total': True, 'bits': 'AQ=='},
                   {'mode': 'fixed', 'total': 3.0, 'bits': 'AQ=='},
                   {'mode': 'fixed', 'total': 3, 'bits': ''},
                   {'mode': 'fixed', 'total': 3, 'bits': 'AQ==\n'},
                   {'mode': 'fixed', 'total': 3, 'bits': '!!!!'},
                   {'mode': 'fixed', 'total': 3, 'bits': 'AR=='},
                   {'mode': 'fixed', 'total': 3, 'bits': 'gA=='},
                   {'mode': 'fixed', 'total': 3, 'bits': 'AA=='},
                   {'mode': 'fixed', 'total': 3, 'bits': 'AQ==', 'extra': 1}]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.service.start({'scan_id': sid, 'selection': value})
        self.assertEqual(self.lib.rows('SELECT * FROM import_tasks'), [])
        self.assertEqual(self.camera.downloads, [])

    def test_hundred_thousand_flags_fit_body_limit_and_decode_first_last(self):
        entries = [{'source_key': key('large-' + str(i))} for i in range(100000)]
        body = {'selection': selection(len(entries), [0, 99999])}
        self.assertEqual(len(base64.b64decode(body['selection']['bits'])), 12500)
        self.assertLess(len(json.dumps(body).encode()), 64 * 1024)
        chosen, persisted = self.service._selection({'entries': entries}, body)
        self.assertEqual(chosen, [entries[0], entries[-1]])
        self.assertEqual(persisted['mode'], 'fixed')
        self.assertEqual(persisted['keys'], [entries[0]['source_key'], entries[-1]['source_key']])
        self.assertEqual(persisted['excluded_count'], 99998)

    def test_two_slots_same_name_copy_only_selected_version(self):
        self.camera.catalog = []
        self.camera.bodies = {}
        first = self.camera.add('slot1', 'SAME.JPG', image_bytes('red'), slot=1)
        second = self.camera.add('slot2', 'SAME.JPG', image_bytes('green'), slot=2)
        sid = self.scan(media='photo')
        # Fresh enumeration may reorder slots. The reviewed bit identifies the
        # original key, not the same position in a later camera inventory.
        self.camera.catalog.reverse()
        tid = self.service.start({'scan_id': sid, 'selection': selection(2, [1])})['id']
        self.wait_done(tid)
        self.assertEqual([record[:2] for record in self.camera.downloads], [('slot2', 2)])
        self.assertEqual(self.lib.rows('SELECT source_key FROM import_items WHERE task_id=?', (tid,)),
                         [{'source_key': second['source_key']}])
        asset = self.lib.rows('SELECT path FROM assets')[0]
        self.assertEqual(Path(asset['path']).read_bytes(), self.camera.bodies['slot2'])
        self.assertNotEqual(first['source_key'], second['source_key'])
        task = self.public_task(tid)
        self.assertEqual(task['selection_mode'], 'fixed')
        self.assertEqual(task['excluded_count'], 1)
        self.assertEqual(task['media'], 'photo')
        self.assertFalse(task['can_resume'])

    def test_legacy_unprovided_selection_still_imports_all_matches(self):
        sid = self.scan(media='photo')
        tid = self.service.start({'scan_id': sid})['id']
        self.wait_done(tid)
        self.assertEqual({record[0] for record in self.camera.downloads}, {'photo', 'raw'})
        self.assertEqual(self.public_task(tid)['selection_mode'], 'all')
        self.assertEqual(len(self.lib.rows('SELECT * FROM assets')), 2)

    def test_fixed_watch_never_expands_to_new_matching_shot(self):
        sid = self.scan(media='photo')
        self.camera.add('new', 'NEW.JPG', image_bytes('green'))
        with self.fast_watch():
            tid = self.service.start({'scan_id': sid, 'watch': True, 'selection': selection(2, [0])})['id']
        self.wait_done(tid)
        wait_for(lambda: not self.service.threads[tid].is_alive())
        self.assertEqual(self.camera.calls, 2)
        self.assertEqual([record[0] for record in self.camera.downloads], ['photo'])
        self.assertEqual(len(self.lib.rows('SELECT * FROM assets')), 1)
        self.assertEqual(self.public_task(tid)['selection_mode'], 'fixed')

    def test_all_watch_still_adds_new_matching_shot(self):
        self.camera.catalog = [self.camera.catalog[0]]
        added = [False]
        def add_shot(camera):
            if camera.calls >= 3 and not added[0]:
                camera.add('new', 'NEW.JPG', image_bytes('green'))
                added[0] = True
        self.camera.on_scan = add_shot
        sid = self.scan(media='photo')
        with self.fast_watch():
            tid = self.service.start({'scan_id': sid, 'watch': True, 'selection': {'mode': 'all'}})['id']
        wait_for(lambda: self.public_task(tid)['done'] == 2)
        self.pause(tid)
        self.assertEqual({record[0] for record in self.camera.downloads}, {'photo', 'new'})

    def test_today_watch_keeps_original_day_after_midnight(self):
        self.camera.catalog = [self.camera.catalog[0]]
        added = [False]
        def add_shots(camera):
            if camera.calls >= 3 and not added[0]:
                camera.add('next_day', 'NEXT.JPG', image_bytes('blue', '2020-07-09'),
                           captured='2020-07-09T00:01:02')
                camera.add('same_day', 'LATER.JPG', image_bytes('green'),
                           captured=CAPTURE_DAY + 'T23:59:58')
                added[0] = True
        self.camera.on_scan = add_shots
        sid = self.scan(scope='today', day=CAPTURE_DAY, media='photo')
        class NextDay:
            @staticmethod
            def today():
                return date(2020, 7, 9)
        with self.fast_watch(), patch('import_service.date', NextDay):
            tid = self.service.start({'scan_id': sid, 'watch': True, 'selection': {'mode': 'all'}})['id']
            wait_for(lambda: self.public_task(tid)['done'] == 2)
            self.pause(tid)
        self.assertEqual({record[0] for record in self.camera.downloads}, {'photo', 'same_day'})
        self.assertEqual(self.public_task(tid)['day'], CAPTURE_DAY)

    def test_fixed_watch_keeps_completed_asset_when_source_file_is_removed(self):
        sid = self.scan(media='photo')
        with self.fast_watch():
            tid = self.service.start({'scan_id': sid, 'watch': True, 'selection': selection(2, [0])})['id']
        self.wait_done(tid)
        wait_for(lambda: not self.service.threads[tid].is_alive())
        self.camera.catalog = [entry for entry in self.camera.catalog if entry['source_key'] != key('photo')]
        self.service.control({'id': tid, 'action': 'resume'})
        self.wait_done(tid)
        wait_for(lambda: not self.service.threads[tid].is_alive())
        self.assertEqual(self.task(tid)['error'], '')
        self.assertEqual([record[0] for record in self.camera.downloads], ['photo'])
        asset = self.lib.rows('SELECT * FROM assets')[0]
        self.assertEqual(digest(asset['path']), asset['sha'])

    def test_fixed_source_version_changed_requires_new_scan(self):
        sid = self.scan(media='photo')
        tid = self.queued_fixed_task(sid, [0])
        self.service.control({'id': tid, 'action': 'pause'})
        self.camera.catalog[0]['source_key'] = key('replacement-version')
        self.service.control({'id': tid, 'action': 'resume'})
        wait_for(lambda: self.task(tid)['status'] == 'paused')
        wait_for(lambda: not self.service.threads[tid].is_alive())
        self.assertTrue(self.task(tid)['error'])
        self.assertEqual(self.camera.downloads, [])
        self.assertEqual(self.lib.rows('SELECT * FROM assets'), [])

    def test_fixed_source_missing_requires_new_scan(self):
        sid = self.scan(media='photo')
        tid = self.queued_fixed_task(sid, [0])
        self.service.control({'id': tid, 'action': 'pause'})
        self.camera.catalog = self.camera.catalog[1:]
        self.service.control({'id': tid, 'action': 'resume'})
        wait_for(lambda: self.task(tid)['status'] == 'paused')
        wait_for(lambda: not self.service.threads[tid].is_alive())
        self.assertTrue(self.task(tid)['error'])
        self.assertEqual(self.camera.downloads, [])

    def check_changed_camera_filter(self, field, value):
        sid = self.scan(media='photo', protected_only=True, min_rating=3)
        tid = self.queued_fixed_task(sid, [0])
        self.service.control({'id': tid, 'action': 'pause'})
        self.camera.catalog[0][field] = value
        self.service.control({'id': tid, 'action': 'resume'})
        self.wait_done(tid)
        self.assertEqual(self.camera.downloads, [])
        self.assertEqual(self.lib.rows('SELECT status FROM import_items WHERE task_id=?', (tid,)), [{'status': 'excluded'}])

    def test_unprotected_selected_file_is_excluded_without_expanding_selection(self):
        self.check_changed_camera_filter('protected', False)

    def test_lowered_rating_selected_file_is_excluded_without_expanding_selection(self):
        self.check_changed_camera_filter('rating', 1)

    def test_today_capture_day_frozen_across_midnight_resume(self):
        sid = self.scan(scope='today', day=CAPTURE_DAY, media='photo')
        tid = self.queued_fixed_task(sid, [0])
        self.service.control({'id': tid, 'action': 'pause'})
        class NextDay:
            @staticmethod
            def today():
                return date(2020, 7, 9)
        with patch('import_service.date', NextDay):
            self.service.control({'id': tid, 'action': 'resume'})
            self.wait_done(tid)
        task = self.public_task(tid)
        self.assertEqual(task['scope'], 'today')
        self.assertEqual(task['day'], CAPTURE_DAY)
        self.assertEqual([record[0] for record in self.camera.downloads], ['photo'])
        asset = self.lib.rows('SELECT path FROM assets')[0]
        self.assertEqual(Path(asset['path']).parent.parent.name, CAPTURE_DAY)

    def test_restart_preserves_selection_but_requires_sony_auth_again(self):
        sid = self.scan(media='photo')
        tid = self.queued_fixed_task(sid, [1])
        before = self.task(tid)['manifest']
        self.service.close()
        self.lib.close()
        self.lib = Library(self.root / 'data')
        self.service = ImportService(self.lib, self.camera)
        self.assertEqual(self.task(tid)['manifest'], before)
        selected = json.loads(before)['selection']
        self.assertEqual(selected['mode'], 'fixed')
        self.assertEqual(selected['keys'], [key('raw')])
        task = self.public_task(tid)
        self.assertEqual(task['status'], 'paused')
        self.assertTrue(task['needs_auth'])
        self.assertFalse(task['can_resume'])
        self.assertFalse(task['worker_active'])
        with self.assertRaises(ValueError):
            self.service.control({'id': tid, 'action': 'resume'})
        self.assertNotIn(PRIVATE_AUTH, self.task(tid)['manifest'] + json.dumps(self.service.state()))

    def test_cancelled_task_is_not_resumable(self):
        sid = self.scan(media='photo')
        tid = self.queued_fixed_task(sid, [0])
        self.service.control({'id': tid, 'action': 'cancel'})
        task = self.public_task(tid)
        self.assertEqual(task['status'], 'cancelled')
        self.assertFalse(task['can_resume'])
        self.assertFalse(task['worker_active'])
        with self.assertRaises(ValueError):
            self.service.control({'id': tid, 'action': 'resume'})
        self.assertEqual(self.camera.downloads, [])


class ImportSelectionHTTPTests(SelectionFixtures):
    def setUp(self):
        super().setUp()
        self.receiver = Receiver(self.lib)
        try:
            with patch('app.ImportService', return_value=self.service):
                self.server = make_server(self.lib, self.receiver, 0)
            self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.server_thread.start()
            self.url = 'http://127.0.0.1:' + str(self.server.server_port)
            with urllib.request.urlopen(self.url, timeout=5) as response:
                self.token = response.read().decode().split('name="photodock-token" content="')[1].split('"')[0]
        except Exception:
            if hasattr(self, 'server'):
                self.server.shutdown()
                self.server.server_close()
            if hasattr(self, 'server_thread'):
                self.server_thread.join()
            self.receiver.stop()
            super().tearDown()
            raise

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join()
        self.receiver.stop()
        super().tearDown()

    def post(self, route, body, valid_token=True):
        headers = {'Content-Type': 'application/json'}
        if valid_token:
            headers['X-PhotoDock-Token'] = self.token
        request = urllib.request.Request(self.url + route, json.dumps(body).encode(), headers, method='POST')
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)

    def test_http_pagination_safe_fields_and_fixed_start(self):
        sid = self.scan(media='photo')
        page = self.post('/api/imports/entries', {'scan_id': sid, 'page': 0, 'page_size': 100})
        self.assertEqual(page['total'], 2)
        self.assertEqual([entry['selection_index'] for entry in page['entries']], [0, 1])
        self.assertNotIn(PRIVATE_LOCATOR, json.dumps(page))
        self.assertNotIn(PRIVATE_AUTH, json.dumps(page))
        started = self.post('/api/imports/start', {'scan_id': sid, 'selection': selection(2, [1])})
        self.wait_done(started['id'])
        self.assertEqual([record[0] for record in self.camera.downloads], ['raw'])

    def test_http_entries_requires_session_and_rejects_invalid_page(self):
        sid = self.scan()
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.post('/api/imports/entries', {'scan_id': sid}, valid_token=False)
        self.assertEqual(error.exception.code, 403)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.post('/api/imports/entries', {'scan_id': sid, 'page': -1})
        self.assertEqual(error.exception.code, 400)
        self.assertEqual(self.lib.rows('SELECT * FROM import_tasks'), [])

    def test_http_hundred_thousand_bitset_payload_remains_under_64kb(self):
        sid = self.scan()
        record = self.service.scans[sid]
        record['entries'] = [{'source_key': key('http-' + str(i)), 'name': 'P%06d.JPG' % i,
                              'kind': 'photo', 'bytes': len(self.camera.bodies['photo']),
                              'captured': CAPTURE_DAY + 'T12:13:14'} for i in range(100000)]
        body = {'scan_id': sid, 'selection': selection(100000, [0, 99999])}
        self.assertLess(len(json.dumps(body).encode()), 64 * 1024)
        with patch.object(self.service, '_launch'):
            tid = self.post('/api/imports/start', body)['id']
        items = self.lib.rows('SELECT source_key FROM import_items WHERE task_id=? ORDER BY source_key', (tid,))
        self.assertEqual({item['source_key'] for item in items}, {key('http-0'), key('http-99999')})
        self.assertEqual(len(items), 2)
        self.assertEqual(self.camera.downloads, [])


if __name__ == '__main__':
    unittest.main()
