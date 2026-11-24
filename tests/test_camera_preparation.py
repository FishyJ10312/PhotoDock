"""Standard FTP transport fixtures; these do not emulate camera firmware."""
import ftplib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from core import Library, digest
from receiver import Receiver


class ExtendedPassiveFTP(ftplib.FTP):
    def makepasv(self):
        return ftplib.parse229(self.sendcmd('EPSV'), self.sock.getpeername())


def jpeg(color):
    data=io.BytesIO(); Image.new('RGB',(32,24),color).save(data,'JPEG'); return data.getvalue()


class CameraPreparationTests(unittest.TestCase):
    def exercise(self, client_class):
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'data');lib.stop.set();lib.backup_wake.set();lib.thread.join();lib.backup_thread.join()
            lib.config.update(passive_start=0,passive_end=0)
            lib.settings({'archive_layout':'date_media'})
            receiver=Receiver(lib);client=client_class()
            try:
                receiver.start('127.0.0.1',0)
                client.connect('127.0.0.1',receiver.server.socket.getsockname()[1],timeout=5)
                client.login(lib.config['username'],lib.config['password']);client.mkd('A');client.cwd('A');client.mkd('DCIM');client.cwd('DCIM')
                # Vendor-style paths/extensions, not actual camera protocol captures.
                uploads=[('IMG_0001.JPG',jpeg('red')),('IMG_0001.CR3',b'opaque CR3 transport fixture'),
                         ('DSC_0001.JPG',jpeg('blue')),('DSC_0001.NEF',b'opaque NEF transport fixture'),
                         ('DSCF0001.JPG',jpeg('green')),('DSCF0001.RAF',b'opaque RAF transport fixture'),
                         ('CLIP0001.MP4',b'opaque MP4 transport fixture'),('CLIP0001.MOV',b'opaque MOV transport fixture'),
                         ('IMG_0001.JPG',jpeg('red')),('IMG_0001.JPG',jpeg('yellow'))]
                for name,body in uploads:
                    response=client.storbinary('STOR '+name,io.BytesIO(body));self.assertTrue(response.startswith('226'))
                    pending=lib.rows("SELECT id FROM receipts WHERE status='queued'")
                    self.assertEqual(len(pending),1);lib._ingest(pending[0]['id'])
                rows=lib.rows('SELECT * FROM assets');self.assertEqual(len(rows),9)
                self.assertEqual(len(lib.rows("SELECT * FROM receipts WHERE status='duplicate'")),1)
                self.assertEqual(len(lib.rows("SELECT * FROM assets WHERE name='IMG_0001.JPG'")),2)
                for asset in rows:
                    self.assertEqual(digest(asset['path']),asset['sha'])
                    self.assertEqual(Path(asset['path']).parent.name,'Videos' if asset['kind']=='video' else 'Photos')
                with self.assertRaises(ftplib.error_perm):client.sendcmd('REST 100')
                with self.assertRaises(ftplib.error_perm):client.storbinary('STOR unsupported.EXE',io.BytesIO(b'unsupported fixture'))
                client.quit()
            finally:
                client.close();receiver.stop();lib.close()

    def test_pasv_nested_directories_raw_video_dedup_and_same_name_conflicts(self):
        self.exercise(ftplib.FTP)

    def test_epsv_nested_directories_raw_video_dedup_and_same_name_conflicts(self):
        self.exercise(ExtendedPassiveFTP)

    def test_camera_profiles_do_not_promote_documentation_to_hardware_verification(self):
        profiles=json.loads(subprocess.check_output(['node','-e',"process.stdout.write(JSON.stringify(require('./web/cameras.js')))"],text=True))
        self.assertEqual([k for k,p in profiles.items() if p['ftp']=='verified'],['sony'])
        self.assertFalse(profiles['nikon']['auto_video']);self.assertFalse(profiles['canon']['auto_video'])
        self.assertIn('FT-XH',profiles['fujifilm']['model']);self.assertIsNone(profiles['fujifilm']['auto_video'])
        self.assertEqual(profiles['panasonic']['ftp'],'unconfirmed')
        for p in profiles.values():self.assertTrue(p['url'].startswith('https://'))
