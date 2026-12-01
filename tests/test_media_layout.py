"""Generated images and opaque video/RAW transport fixtures, never private media."""
import io
import ftplib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import urllib.request
import unittest
import uuid
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from core import Library, digest
from backup import attempt_path
from receiver import Receiver
from app import make_server


def photo(color='red'):
    out = io.BytesIO(); exif = Image.Exif(); exif[36867] = '2025:06:07 12:13:14'
    Image.new('RGB', (80, 60), color).save(out, 'JPEG', exif=exif)
    return out.getvalue()


class MediaLayoutTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.lib = Library(self.root / 'data')
        self.lib.stop.set(); self.lib.backup_wake.set()
        self.lib.thread.join(); self.lib.backup_thread.join()

    def tearDown(self):
        self.lib.close(); self.temp.cleanup()

    def ingest(self, name, body):
        p = self.lib.root / 'inbox' / uuid.uuid4().hex; p.write_bytes(body)
        rid = self.lib.enqueue(p, name, 'generated layout fixture'); self.lib._ingest(rid)
        return self.lib.rows('SELECT * FROM receipts WHERE id=?', (rid,))[0]

    def test_images_raw_and_movies_have_separate_groups_and_date_fallback(self):
        self.lib.settings({'archive_layout': 'date_media'})
        fixtures = {'photo.JPG': photo(), 'raw.ARW': b'opaque RAW fixture',
                    'movie.MP4': b'opaque MP4 fixture', 'movie.MOV': b'opaque MOV fixture'}
        for name, body in fixtures.items(): self.ingest(name, body)
        for a in self.lib.rows('SELECT * FROM assets'):
            group = 'Videos' if a['kind'] == 'video' else 'Photos'
            day = '2025-06-07' if a['name'] == 'photo.JPG' else a['created'][:10]
            self.assertEqual(a['archive_group'], group)
            self.assertEqual(Path(a['path']).parent, Path(self.lib.config['library']) / day[:4] / day / group)
            self.assertEqual(Path(a['path']).read_bytes(), fixtures[a['name']])
            self.assertEqual(digest(a['path']), a['sha'])

    def test_switching_layout_does_not_move_or_duplicate_existing_files(self):
        body = photo(); self.ingest('photo.JPG', body)
        old = self.lib.rows('SELECT * FROM assets')[0]
        self.assertEqual(old['archive_group'], '')
        self.lib.settings({'archive_layout': 'date_media'})
        self.assertEqual(self.ingest('photo.JPG', body)['status'], 'duplicate')
        self.assertEqual(self.lib.rows('SELECT * FROM assets')[0]['path'], old['path'])
        self.assertEqual(Path(old['path']).read_bytes(), body)
        self.ingest('new.JPG', photo('blue'))
        new = self.lib.rows("SELECT * FROM assets WHERE name='new.JPG'")[0]
        self.assertEqual(Path(new['path']).parent.name, 'Photos')
        # Recovery of a lost fixture keeps its original layout, even after a switch.
        Path(old['path']).unlink()
        self.ingest('photo.JPG', body)
        self.assertEqual(self.lib.rows('SELECT path FROM assets WHERE id=?', (old['id'],))[0]['path'], old['path'])

    def test_nas_retry_preserves_ingest_group_when_setting_changes(self):
        nas = self.root / 'nas'; nas.mkdir()
        self.lib.settings({'nas': str(nas), 'archive_layout': 'date_media'})
        self.ingest('movie.MP4', b'opaque video fixture')
        self.lib.settings({'archive_layout': 'date'})
        offline = self.root / 'offline'; nas.rename(offline)
        self.lib.backup_pending()
        a = self.lib.rows('SELECT * FROM assets')[0]; self.assertEqual(a['backup'], 'error')
        offline.rename(nas); self.lib.backup_pending()
        a = self.lib.rows('SELECT * FROM assets')[0]
        self.assertEqual(a['backup'], 'done')
        self.assertEqual(Path(a['backup_path']).parent, nas.resolve() / a['created'][:10] / 'Videos')
        self.assertEqual(digest(a['backup_path']), a['sha'])
        self.assertEqual(list(nas.rglob('*.part')), [])
        self.assertEqual(list((self.lib.root / 'backup-attempts').glob('*.json')), [])

    def test_settings_persist_and_reject_invalid_layout_without_mutation(self):
        self.lib.settings({'archive_layout': 'date_media'}); before = dict(self.lib.config)
        for value in ('../outside', '', None, True, []):
            with self.subTest(value=value):
                with self.assertRaises(ValueError): self.lib.settings({'archive_layout': value})
                self.assertEqual(self.lib.config, before)
        self.lib.close(); self.lib = Library(self.root / 'data')
        self.assertEqual(self.lib.config, before)

    def test_legacy_database_migration_preserves_rows_and_old_layout(self):
        self.ingest('photo.JPG', photo()); old = self.lib.rows('SELECT * FROM assets')[0]
        self.lib.close()
        db = sqlite3.connect(self.root / 'data/library.sqlite3')
        cols = [r[1] for r in db.execute('PRAGMA table_info(assets)') if r[1] != 'archive_group']
        db.execute('ALTER TABLE assets RENAME TO assets_before_test')
        db.execute('CREATE TABLE assets AS SELECT '+','.join(cols)+' FROM assets_before_test')
        db.execute('DROP TABLE assets_before_test'); db.commit(); db.close()
        self.lib = Library(self.root / 'data')
        new = self.lib.rows('SELECT * FROM assets')[0]
        self.assertEqual(old, new); self.assertEqual(digest(new['path']), old['sha'])

    def test_backup_ownership_paths_include_validated_group(self):
        req = {'nas': str(self.root), 'day': '2025-06-07', 'id': 'a'*32, 'attempt': 'b'*32}
        legacy = attempt_path(req)
        self.assertEqual(legacy.parent, self.root / req['day'])
        req['media_group'] = 'Videos'
        self.assertEqual(attempt_path(req).parent, self.root / req['day'] / 'Videos')
        for value in ('../originals', '/tmp', 'Videos/../Photos', None):
            req['media_group'] = value
            with self.assertRaises(ValueError): attempt_path(req)

    def test_http_setting_and_ftp_mixed_files_follow_layout(self):
        self.lib.config.update(passive_start=0, passive_end=0)
        receiver = Receiver(self.lib); server = make_server(self.lib, receiver, 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        client = ftplib.FTP()
        try:
            url = 'http://127.0.0.1:' + str(server.server_port)
            with urllib.request.urlopen(url) as response:
                token = response.read().decode().split('name="photodock-token" content="')[1].split('"')[0]
            request = urllib.request.Request(url + '/api/settings',
                json.dumps({'archive_layout': 'date_media'}).encode(),
                headers={'X-PhotoDock-Token': token}, method='POST')
            with urllib.request.urlopen(request) as response: self.assertTrue(json.load(response)['ok'])
            receiver.start('127.0.0.1', 0)
            client.connect('127.0.0.1', receiver.server.socket.getsockname()[1], timeout=5)
            client.login('camera', self.lib.config['password'])
            for name, body, group in [('photo.JPG', photo(), 'Photos'),
                                      ('clip.MP4', b'opaque video transport fixture', 'Videos')]:
                self.assertTrue(client.storbinary('STOR ' + name, io.BytesIO(body)).startswith('226'))
                rid = self.lib.rows('SELECT id FROM receipts WHERE name=?', (name,))[0]['id']
                self.lib._ingest(rid)
                a = self.lib.rows('SELECT * FROM assets WHERE name=?', (name,))[0]
                self.assertEqual(Path(a['path']).parent.name, group)
                self.assertEqual(Path(a['path']).read_bytes(), body)
            client.quit()
        finally:
            client.close(); receiver.stop(); server.shutdown(); server.server_close(); thread.join()

if __name__ == '__main__': unittest.main()
