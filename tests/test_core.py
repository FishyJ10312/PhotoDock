import ftplib
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from core import Library, digest
from receiver import Receiver
from app import make_server


def jpg(color='red'):
    buf = io.BytesIO()
    Image.new('RGB', (120, 80), color).save(buf, format='JPEG')
    return buf.getvalue()


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = Library(Path(self.tmp.name) / 'data')
        self.lib.config.update(passive_start=0, passive_end=0)

    def tearDown(self):
        self.lib.close()
        self.tmp.cleanup()

    def upload(self, data=None, name='DSC00001.JPG'):
        p = self.lib.root / 'inbox' / ('test-' + str(time.time_ns()))
        p.write_bytes(data if data is not None else jpg())
        rid = self.lib.enqueue(p, name, 'test')
        self.lib.pending.join()
        return self.lib.rows('SELECT * FROM receipts WHERE id=?', (rid,))[0]

    def test_archive_duplicate_and_filename_collision(self):
        data = jpg()
        self.assertEqual(self.upload(data)['status'], 'done')
        self.assertEqual(self.upload(data)['status'], 'duplicate')
        self.assertEqual(self.upload(jpg('blue'))['status'], 'done')
        assets = self.lib.rows('SELECT * FROM assets')
        self.assertEqual(len(assets), 2)
        self.assertNotEqual(assets[0]['path'], assets[1]['path'])
        for a in assets:
            self.assertEqual(digest(a['path']), a['sha'])

    def test_missing_original_recovered_by_retransmission(self):
        data = jpg()
        self.upload(data)
        a = self.lib.rows('SELECT * FROM assets')[0]
        Path(a['path']).unlink()
        self.assertEqual(self.upload(data)['status'], 'done')
        assets = self.lib.rows('SELECT * FROM assets')
        self.assertEqual(len(assets), 1)
        self.assertEqual(assets[0]['id'], a['id'])
        self.assertEqual(Path(assets[0]['path']).read_bytes(), data)

    def test_modified_original_preserved_and_recovered(self):
        data = jpg()
        self.upload(data)
        a = self.lib.rows('SELECT * FROM assets')[0]
        Path(a['path']).write_bytes(b'externally modified')
        self.assertEqual(self.upload(data)['status'], 'done')
        recovered = self.lib.rows('SELECT * FROM assets')[0]
        self.assertEqual(Path(a['path']).read_bytes(), b'externally modified')
        self.assertEqual(Path(recovered['path']).read_bytes(), data)

    def test_bad_image_retained_for_inspection(self):
        r = self.upload(b'not a JPEG')
        self.assertEqual(r['status'], 'error')
        self.assertTrue(Path(r['stage']).exists())
        self.assertEqual(len(self.lib.rows('SELECT * FROM assets')), 0)

    def test_nas_offline_retry_and_hash(self):
        nas = Path(self.tmp.name) / 'nas'
        nas.mkdir()
        self.lib.settings({'nas': str(nas)})
        offline = nas.with_name('nas-offline')
        nas.rename(offline)
        self.upload()
        self.lib.backup_pending()
        a = self.lib.rows('SELECT * FROM assets')[0]
        self.assertEqual(a['backup'], 'error')
        self.assertTrue(Path(a['path']).exists())
        self.assertFalse(nas.exists())
        offline.rename(nas)
        self.lib.backup_pending()
        a = self.lib.rows('SELECT * FROM assets')[0]
        self.assertEqual(a['backup'], 'done')
        self.assertEqual(digest(a['backup_path']), a['sha'])

    def test_invalid_settings_do_not_mutate(self):
        before = dict(self.lib.config)
        with self.assertRaises(ValueError):
            self.lib.settings({'library': str(self.lib.root / 'spool')})
        self.assertEqual(before, self.lib.config)
        with self.assertRaises(ValueError):
            self.lib.settings({'nas': str(Path(self.tmp.name) / 'offline')})

    def test_ftp_upload_auth_and_path_isolation(self):
        receiver = Receiver(self.lib)
        receiver.start('127.0.0.1', 0)
        port = receiver.server.socket.getsockname()[1]
        try:
            client = ftplib.FTP()
            client.connect('127.0.0.1', port, timeout=5)
            with self.assertRaises(ftplib.error_perm):
                client.login('camera', 'incorrect')
            client.login('camera', self.lib.config['password'])
            self.lib.storage_error = 'injected receipt storage fault'
            try:
                with self.assertRaises(ftplib.error_temp):
                    client.storbinary('STOR rejected.JPG', io.BytesIO(jpg()))
            finally:
                self.lib.storage_error = ''
            client.mkd('DCIM'); client.cwd('DCIM')
            client.storbinary('STOR DSC00001.JPG', io.BytesIO(jpg()))
            client.storbinary('STOR DSC00001.JPG', io.BytesIO(jpg()))
            client.storbinary('STOR ../../outside.JPG', io.BytesIO(jpg('green')))
            with self.assertRaises(ftplib.error_perm):
                client.storbinary('STOR file.exe', io.BytesIO(b'bad'))
            with self.assertRaises(ftplib.error_perm):
                client.sendcmd('REST 10')
            client.quit()
            self.lib.pending.join()
            self.assertEqual(len(self.lib.rows('SELECT * FROM assets')), 2)
            self.assertFalse((self.lib.root / 'outside.JPG').exists())
            self.assertFalse((Path(self.tmp.name) / 'outside.JPG').exists())
        finally:
            receiver.stop()

    def test_http_csrf_host_and_local_import(self):
        receiver = Receiver(self.lib)
        server = make_server(self.lib, receiver, 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        url = f'http://127.0.0.1:{server.server_port}'
        try:
            html = urllib.request.urlopen(url).read().decode()
            token = html.split('name="photodock-token" content="')[1].split('"')[0]
            req = urllib.request.Request(url+'/api/settings', b'{}', method='POST')
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(req)
            self.assertEqual(error.exception.code, 403)
            req = urllib.request.Request(url+'/api/state', headers={'Host': 'evil.example'})
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(req)
            req = urllib.request.Request(url+'/api/import?name=photo.jpg', jpg(), headers={'X-PhotoDock-Token':token}, method='POST')
            self.assertEqual(urllib.request.urlopen(req).status, 200)
            self.lib.pending.join()
            self.assertEqual(len(self.lib.rows('SELECT * FROM assets')), 1)
            status = json.load(urllib.request.urlopen(url+'/api/state'))
            self.assertNotIn('password', status['config'])
            self.assertEqual(status['storage_error'], '')
        finally:
            server.shutdown(); server.server_close(); thread.join()

    def test_ftp_interrupt_then_restart_and_retransmit(self):
        receiver = Receiver(self.lib)
        receiver.start('127.0.0.1', 0)
        client = ftplib.FTP()
        try:
            client.connect('127.0.0.1', receiver.server.socket.getsockname()[1], timeout=5)
            client.login('camera', self.lib.config['password'])
            client.voidcmd('TYPE I')
            data = client.transfercmd('STOR interrupted.JPG')
            data.sendall(jpg()[:100])
            # ABOR while the data stream is still open, before normal EOF.
            client.putcmd('ABOR')
            self.assertTrue(client.getmultiline().startswith('426'))
            self.assertTrue(client.getmultiline().startswith('226'))
            data.close(); client.close()
            receiver.stop()
            self.lib.pending.join()
            self.assertEqual(len(self.lib.rows('SELECT * FROM assets')), 0)
            self.assertTrue(list((self.lib.root / 'inbox').rglob('interrupted.JPG')))
            receiver.start('127.0.0.1', 0)
            client.connect('127.0.0.1', receiver.server.socket.getsockname()[1], timeout=5)
            client.login('camera', self.lib.config['password'])
            client.storbinary('STOR interrupted.JPG', io.BytesIO(jpg()))
            client.quit()
            self.lib.pending.join()
            self.assertEqual(len(self.lib.rows('SELECT * FROM assets')), 1)
            self.assertFalse(self.lib.rows("SELECT * FROM events WHERE message LIKE '%异常停止%'"))
        finally:
            client.close(); receiver.stop()


if __name__ == '__main__':
    unittest.main()
