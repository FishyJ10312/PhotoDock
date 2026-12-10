import ftplib
import io
import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
import db_backup
import import_service
from core import Library
from receiver import Receiver
from app import make_server
from version import APP_VERSION


def jpg(color='red'):
    buf = io.BytesIO()
    Image.new('RGB', (64, 48), color).save(buf, format='JPEG')
    return buf.getvalue()


def wait_for(check, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(.05)
    raise AssertionError('timed out')


class DatabaseBackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'data'

    def open(self):
        lib = Library(self.root)
        self.addCleanup(lambda: lib.closed or lib.close())
        return lib

    def test_new_library_gets_daily_copy_but_no_upgrade_copy(self):
        lib = self.open()
        wait_for(lambda: any(item['reason'] == 'daily' for item in db_backup.listing(self.root)))
        self.assertFalse([item for item in db_backup.listing(self.root) if item['reason'] == 'upgrade'])
        self.assertEqual(lib.db.execute('PRAGMA user_version').fetchone()[0], db_backup.SCHEMA_VERSION)
        self.assertEqual(lib.rows("SELECT value FROM app_meta WHERE key='last_app_version'")[0]['value'], APP_VERSION)
        status = lib.database_backup_status()
        self.assertEqual(status['latest']['reason'], 'daily')
        self.assertEqual(status['error'], '')

    def test_library_from_older_build_is_copied_before_schema_changes(self):
        # A database as an older build wrote it: no version marks, no newer tables.
        self.root.mkdir(parents=True)
        old = sqlite3.connect(self.root / 'library.sqlite3')
        old.executescript('''
          CREATE TABLE assets (id TEXT PRIMARY KEY, sha TEXT UNIQUE NOT NULL, name TEXT, path TEXT,
            bytes INTEGER, created TEXT, captured TEXT, source TEXT, kind TEXT,
            preview INTEGER DEFAULT 0, backup TEXT DEFAULT 'disabled', backup_path TEXT DEFAULT '', error TEXT DEFAULT '');
          CREATE TABLE receipts (id TEXT PRIMARY KEY, name TEXT, stage TEXT, source TEXT, status TEXT, error TEXT DEFAULT '', created TEXT);
          CREATE TABLE events (id INTEGER PRIMARY KEY, at TEXT, level TEXT, message TEXT);
          CREATE TABLE jobs (id TEXT PRIMARY KEY, mode TEXT, status TEXT, progress REAL DEFAULT 0, params TEXT, output TEXT DEFAULT '', error TEXT DEFAULT '', created TEXT);
          INSERT INTO assets(id,sha,name,path,bytes,created) VALUES('a1','f'||'0','old.JPG','/x/old.JPG',10,'2026-01-01');
        ''')
        old.commit(); old.close()
        lib = self.open()
        upgrades = [item for item in db_backup.listing(self.root) if item['reason'] == 'upgrade']
        self.assertEqual(len(upgrades), 1)
        copy = sqlite3.connect(upgrades[0]['path'])
        try:
            columns = {row[1] for row in copy.execute('PRAGMA table_info(assets)')}
            self.assertNotIn('archive_group', columns)  # the copy predates the migration
            self.assertEqual(copy.execute('SELECT name FROM assets').fetchall(), [('old.JPG',)])
            self.assertEqual(copy.execute('PRAGMA user_version').fetchone()[0], 0)
        finally:
            copy.close()
        self.assertIn('archive_group', {row[1] for row in lib.db.execute('PRAGMA table_info(assets)')})
        lib.close()
        # Reopening the same build does not copy again.
        self.open()
        self.assertEqual(len([item for item in db_backup.listing(self.root) if item['reason'] == 'upgrade']), 1)

    def test_newer_schema_is_kept_and_reported(self):
        lib = self.open(); lib.db.execute('PRAGMA user_version=9'); lib.db.commit(); lib.close()
        lib = self.open()
        self.assertEqual(lib.db.execute('PRAGMA user_version').fetchone()[0], 9)
        self.assertTrue(lib.rows("SELECT * FROM events WHERE message LIKE '%更新的 Photo Quay%'"))

    def test_pruning_keeps_limits_and_never_touches_other_files(self):
        lib = self.open()
        folder = db_backup.folder(self.root); folder.mkdir(exist_ok=True)
        foreign = folder / 'my-notes.sqlite3'; foreign.write_bytes(b'keep')
        for day in range(1, 10):
            (folder / f'library-202601{day:02d}T000000Z-manual.sqlite3').write_bytes(b'old')
        lib.database_backup()
        manual = [item for item in db_backup.listing(self.root) if item['reason'] == 'manual']
        self.assertEqual(len(manual), db_backup.KEEP['manual'])
        self.assertEqual(manual[0]['name'][:12], 'library-' + time.strftime('%Y', time.gmtime()))
        self.assertEqual(foreign.read_bytes(), b'keep')
        self.assertFalse(list(folder.glob('.partial-*')))

    def test_snapshot_contains_committed_ratings(self):
        lib = self.open()
        lib.execute("INSERT INTO assets(id,sha,name,path,bytes,created) VALUES('a','s','n.JPG','/p',1,'t')")
        lib.execute("INSERT INTO asset_notes(asset_id,rating,revision,updated) VALUES('a',4,1,'t')")
        result = lib.database_backup()
        copy = sqlite3.connect(db_backup.folder(self.root) / result['name'])
        try:
            self.assertEqual(copy.execute('SELECT rating FROM asset_notes').fetchall(), [(4,)])
            self.assertEqual(copy.execute('PRAGMA journal_mode').fetchone()[0], 'delete')
        finally:
            copy.close()

    def test_manual_backup_http_needs_local_session(self):
        lib = self.open()
        server = make_server(lib, Receiver(lib), 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        base = f'http://127.0.0.1:{server.server_port}'
        html = urllib.request.urlopen(base + '/').read().decode()
        self.assertIn(f'content="{APP_VERSION}"', html)
        token = html.split('name="photodock-token" content="')[1].split('"')[0]
        request = urllib.request.Request(base + '/api/library/db-backup', data=b'{}', method='POST')
        with self.assertRaises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(request)
        self.assertEqual(denied.exception.code, 403)
        request.add_header('X-PhotoDock-Token', token)
        result = json.load(urllib.request.urlopen(request))
        self.assertEqual(result['reason'], 'manual')
        state = json.load(urllib.request.urlopen(base + '/api/state'))
        # The daily copy may legitimately land in the same second as this one.
        self.assertIn(result['name'], [item['name'] for item in db_backup.listing(self.root)])
        self.assertIn(state['database_backup']['latest']['reason'], ('manual', 'daily'))


class Usage:
    def __init__(self, free):
        self.free = free


class SpaceTests(unittest.TestCase):
    def test_import_refuses_when_destination_cannot_hold_selection(self):
        entries = [{'bytes': 3 * 1024 ** 3}, {'bytes': 1024 ** 3}]
        free = {'/dest': 4 * 1024 ** 3, '/data': 10 * 1024 ** 3}
        with patch('import_service.shutil.disk_usage', side_effect=lambda p: Usage(free[str(p)])):
            message = import_service.space_problem('/dest', '/data', entries)
            self.assertIn('原片位置剩余 4.0 GB', message)
            self.assertIn('最多需要 4.0 GB', message)
            free['/dest'] = 5 * 1024 ** 3
            self.assertEqual(import_service.space_problem('/dest', '/data', entries), '')
            free['/data'] = 3 * 1024 ** 3
            self.assertIn('数据目录', import_service.space_problem('/dest', '/data', entries))

    def test_offline_destination_is_left_to_the_archive_step(self):
        def usage(path):
            if str(path) == '/dest':
                raise FileNotFoundError(path)
            return Usage(10 * 1024 ** 3)
        with patch('import_service.shutil.disk_usage', side_effect=usage):
            self.assertEqual(import_service.space_problem('/dest', '/data', [{'bytes': 10}]), '')

    def test_ftp_refuses_when_photo_library_is_nearly_full(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        lib = Library(Path(tmp.name) / 'data'); self.addCleanup(lib.close)
        lib.config.update(passive_start=0, passive_end=0)
        receiver = Receiver(lib); receiver.start('127.0.0.1', 0); self.addCleanup(receiver.stop)
        library = str(Path(lib.config['library']).resolve())
        real = __import__('shutil').disk_usage
        def usage(path):
            return Usage(1024 ** 2) if str(Path(path).resolve()) == library else real(path)
        client = ftplib.FTP(); client.connect('127.0.0.1', receiver.server.socket.getsockname()[1], timeout=5)
        client.login('camera', lib.config['password'])
        try:
            with patch('receiver.shutil.disk_usage', side_effect=usage):
                with self.assertRaises(ftplib.error_temp) as refused:
                    client.storbinary('STOR DSC1.JPG', io.BytesIO(jpg()))
            self.assertIn('photo library', str(refused.exception))
            self.assertTrue(lib.rows("SELECT * FROM events WHERE message LIKE '%原片位置剩余空间不足%'"))
            client.storbinary('STOR DSC1.JPG', io.BytesIO(jpg()))
        finally:
            client.quit()
        lib.pending.join()
        wait_for(lambda: lib.rows("SELECT count(*) n FROM assets")[0]['n'] == 1)


if __name__ == '__main__':
    unittest.main()
