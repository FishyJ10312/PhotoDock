import errno
import ftplib
import io
import socket
import struct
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
from core import Library, digest
from receiver import Receiver
from app import make_server


def jpg():
    out = io.BytesIO()
    Image.new('RGB',(80,60),'red').save(out,'JPEG')
    return out.getvalue()


class ReceiveSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.lib = Library(self.root/'data')
        self.lib.config.update(passive_start=0, passive_end=0)

    def tearDown(self):
        self.lib.close()
        self.tmp.cleanup()

    def wait_for(self, fn, seconds=3):
        end = time.monotonic()+seconds
        while time.monotonic()<end:
            if fn(): return True
            time.sleep(.02)
        return bool(fn())

    def client(self, receiver):
        client = ftplib.FTP()
        client.connect('127.0.0.1',receiver.server.socket.getsockname()[1],timeout=5)
        client.login('camera',self.lib.config['password'])
        client.voidcmd('TYPE I')
        return client

    def test_rst_prefixes_are_not_complete_receipts_or_assets(self):
        receiver=Receiver(self.lib);receiver.start('127.0.0.1',0)
        client=self.client(receiver)
        try:
            for ext in ['ARW','HEIC','MP4']:
                with self.subTest(ext=ext):
                    name='broken.'+ext
                    stream=client.transfercmd('STOR '+name)
                    prefix=(ext.encode()*90000)[:262144]
                    stream.sendall(prefix)
                    self.assertTrue(self.wait_for(lambda:any(p.stat().st_size>=196608 for p in (self.lib.root/'inbox').rglob(name))))
                    stream.setsockopt(socket.SOL_SOCKET,socket.SO_LINGER,struct.pack('ii',1,0))
                    stream.close()
                    with self.assertRaises(ftplib.error_temp) as error:
                        client.voidresp()
                    self.assertTrue(str(error.exception).startswith('426'))
            self.lib.pending.join()
            self.assertEqual(self.lib.rows('SELECT * FROM receipts'),[])
            self.assertEqual(self.lib.rows('SELECT * FROM assets'),[])
            self.assertTrue(list((self.lib.root/'inbox').rglob('broken.ARW')))
        finally:
            client.close();receiver.stop()

    def test_ftp_handoff_failure_is_not_226_and_same_name_cannot_truncate_previous(self):
        receiver=Receiver(self.lib);receiver.start('127.0.0.1',0)
        client=self.client(receiver)
        payloads=[b'first complete received bytes',b'other complete received bytes']
        try:
            with patch.object(self.lib,'enqueue',side_effect=OSError(errno.EIO,'injected handoff failure')):
                for content in payloads:
                    with self.assertRaises(ftplib.error_temp):
                        client.storbinary('STOR same.ARW',io.BytesIO(content))
            retained=[p.read_bytes() for p in (self.lib.root/'inbox').rglob('same.ARW')]
            self.assertCountEqual(retained,payloads)
            self.assertEqual(self.lib.rows('SELECT * FROM assets'),[])
        finally:
            client.close();receiver.stop()

    def test_ftp_226_has_durable_receipt_before_completion_callback(self):
        receiver=Receiver(self.lib);receiver.start('127.0.0.1',0)
        client=self.client(receiver)
        observed=[]
        original=client.voidresp
        enqueue=self.lib.enqueue
        def delayed_enqueue(*args,**kwargs):
            time.sleep(.2)
            return enqueue(*args,**kwargs)
        def capture_response():
            response=original()
            observed.append((response,len(self.lib.rows('SELECT * FROM receipts'))))
            return response
        try:
            with patch.object(client,'voidresp',side_effect=capture_response):
                with patch.object(self.lib,'enqueue',side_effect=delayed_enqueue):
                    client.storbinary('STOR complete.JPG',io.BytesIO(jpg()))
            self.assertTrue(observed[-1][0].startswith('226'))
            self.assertEqual(observed[-1][1],1)
            self.lib.pending.join()
            self.assertEqual(len(self.lib.rows('SELECT * FROM assets')),1)
        finally:
            client.close();receiver.stop()

    def test_directory_sync_failure_keeps_full_spool_and_journal(self):
        p=self.lib.root/'inbox/input.jpg';content=jpg();p.write_bytes(content)
        import core
        original=core.sync_directory
        def failing_sync(path):
            if Path(self.lib.config['library']) in Path(path).parents or Path(path)==Path(self.lib.config['library']):
                raise OSError(errno.EIO,'injected original-directory sync failure')
            return original(path)
        with patch('core.sync_directory',side_effect=failing_sync):
            rid=self.lib.enqueue(p,p.name,'directory durability test')
            self.lib.pending.join()
        receipt=self.lib.rows('SELECT * FROM receipts WHERE id=?',(rid,))[0]
        self.assertEqual(receipt['status'],'error')
        self.assertEqual(Path(receipt['stage']).read_bytes(),content)
        self.assertTrue((self.lib.root/'spool'/(rid+'.receipt.json')).is_file())
        self.assertEqual(self.lib.rows('SELECT * FROM assets'),[])
        self.lib.retry();self.lib.pending.join()
        self.assertEqual(len(self.lib.rows('SELECT * FROM assets')),1)

    def test_http_handoff_failure_retains_complete_body_for_restart(self):
        receiver=Receiver(self.lib);server=make_server(self.lib,receiver,0)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        content=jpg()
        try:
            url='http://127.0.0.1:'+str(server.server_port)
            html=urllib.request.urlopen(url).read().decode()
            token=html.split('name="photodock-token" content="')[1].split('"')[0]
            import core
            original=core.os.replace
            def fail_move(source,destination):
                if Path(destination).parent==self.lib.root/'spool' and str(destination).endswith('.jpg'):
                    raise OSError(errno.EIO,'injected HTTP handoff failure')
                return original(source,destination)
            request=urllib.request.Request(url+'/api/import?name=photo.jpg',content,headers={'X-PhotoDock-Token':token},method='POST')
            with patch('core.os.replace',side_effect=fail_move):
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(request)
                self.assertEqual(error.exception.code,400)
            self.assertTrue(self.wait_for(lambda:any(p.read_bytes()==content for p in (self.lib.root/'inbox').glob('*.upload'))))
        finally:
            server.shutdown();server.server_close();thread.join()
        self.lib.close();self.lib=Library(self.root/'data')
        self.lib.config.update(passive_start=0, passive_end=0)
        self.lib.pending.join()
        asset=self.lib.rows('SELECT * FROM assets')[0]
        self.assertEqual(Path(asset['path']).read_bytes(),content)

    def test_restart_reuses_retained_full_receipt_when_done_original_is_missing(self):
        self.lib.stop.set();self.lib.backup_wake.set()
        self.lib.thread.join();self.lib.backup_thread.join()
        source=self.lib.root/'inbox/retained.jpg';content=jpg();source.write_bytes(content)
        rid=self.lib.enqueue(source,source.name,'completed receipt recovery')
        journal=self.lib.root/'spool'/(rid+'.receipt.json')
        saved=journal.read_bytes()
        stage=Path(self.lib.rows('SELECT stage FROM receipts')[0]['stage'])
        self.lib._ingest(rid)
        original=self.lib.rows('SELECT * FROM assets')[0]
        Path(original['path']).unlink()
        stage.write_bytes(content);journal.write_bytes(saved)
        self.lib.close();self.lib=Library(self.root/'data')
        self.lib.config.update(passive_start=0, passive_end=0)
        self.lib.pending.join()
        recovered=self.lib.rows('SELECT * FROM assets')[0]
        self.assertEqual(recovered['id'],original['id'])
        self.assertEqual(Path(recovered['path']).read_bytes(),content)
