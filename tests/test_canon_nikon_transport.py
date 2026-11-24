"""Generated standard-client protocol tests, NOT camera firmware emulation."""
import ftplib
import hashlib
import io
import json
from pathlib import Path
import socket
import struct
import sys
import tempfile
import time
import unittest
import uuid
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import Library, digest
from receiver import Receiver
from test_camera_preparation import ExtendedPassiveFTP, jpeg


class CanonNikonTransportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = Library(Path(self.tmp.name)/'data')
        self.lib.stop.set(); self.lib.backup_wake.set()
        self.lib.thread.join(); self.lib.backup_thread.join()
        self.lib.config.update(passive_start=0, passive_end=0)
        self.nas = Path(self.tmp.name)/'nas'; self.nas.mkdir()
        self.lib.settings({'archive_layout':'date_media', 'nas':str(self.nas)})
        self.receiver=Receiver(self.lib); self.receiver.start('127.0.0.1',0)
        self.clients=[]

    def tearDown(self):
        for c in self.clients:c.close()
        self.receiver.stop(); self.lib.close(); self.tmp.cleanup()

    def client(self, cls=ftplib.FTP):
        c=cls(); c.connect('127.0.0.1',self.receiver.server.socket.getsockname()[1],timeout=5)
        c.login(self.lib.config['username'],self.lib.config['password']); c.voidcmd('TYPE I')
        self.clients.append(c); return c

    def wait_for(self, fn):
        until=time.monotonic()+4
        while time.monotonic()<until:
            if fn():return
            time.sleep(.02)
        self.assertTrue(fn())

    def ingest(self):
        for r in self.lib.rows("SELECT id FROM receipts WHERE status='queued'"):
            self.lib._ingest(r['id'])

    def test_all_formats_pasv_epsv_archiving_and_nas_bytes(self):
        fixtures={'IMG_1001.JPG':jpeg('red'), 'IMG_1001.CR3':b'opaque CR3',
                  'IMG_1002.HIF':b'opaque HIF', 'CLIP0001.CRM':b'opaque CRM',
                  'DSC_1001.NEF':b'opaque NEF', 'DSC_1002.hif':b'opaque nikon HIF',
                  'DSC_1003.NEV':b'opaque NEV', 'DSC_1003.MP4':b'opaque proxy MP4',
                  'DSC_1004.mov':b'opaque MOV'}
        for cls in (ftplib.FTP,ExtendedPassiveFTP):
            c=self.client(cls)
            # Canon-style hierarchy supported, but final library uses chosen layout.
            for folder in ('A','DCIM','100EOSR5'):c.mkd(folder); c.cwd(folder)
            self.assertIn('100EOSR5',c.pwd())
            for name,data in fixtures.items():
                self.assertTrue(c.storbinary('STOR '+name,io.BytesIO(data)).startswith('226'))
                self.ingest()
            c.quit()
        rows=self.lib.rows('SELECT * FROM assets'); self.assertEqual(len(rows),len(fixtures))
        self.assertEqual(len(self.lib.rows("SELECT * FROM receipts WHERE status='duplicate'")),len(fixtures))
        # Workers are stopped for deterministic tests: one pending copy per call.
        for _ in fixtures:self.lib.backup_pending()
        for a in self.lib.rows('SELECT * FROM assets'):
            group='Videos' if Path(a['name']).suffix.lower() in ('.crm','.nev','.mp4','.mov') else 'Photos'
            self.assertEqual(a['archive_group'],group)
            self.assertEqual(a['kind']=='video',group=='Videos')
            self.assertEqual(Path(a['path']).parent.name,group)
            self.assertEqual(Path(a['backup_path']).parent.name,group)
            self.assertEqual(a['backup'],'done')
            self.assertEqual(Path(a['path']).read_bytes(),fixtures[a['name']])
            self.assertEqual(digest(a['backup_path']),a['sha'])

    def test_capabilities_do_not_offer_unimplemented_resume_or_tls(self):
        c=self.client();features=c.sendcmd('FEAT')
        self.assertIn('EPSV',features); self.assertIn('UTF8',features)
        for unavailable in ('REST STREAM','AUTH TLS','AUTH SSL'):self.assertNotIn(unavailable,features)
        for command in ('REST 0','REST 10','APPE IMG_0001.CR3','AUTH TLS'):
            with self.assertRaises(ftplib.error_perm):c.sendcmd(command)
        for name in ('memo.WAV','meta.XML','meta.CPF','bad.EXE'):
            with self.assertRaises(ftplib.error_perm):c.storbinary('STOR '+name,io.BytesIO(b'unsupported'))
        self.assertEqual(self.lib.rows('SELECT * FROM receipts'),[])
        c.storbinary('STOR IMG_0001.CR3',io.BytesIO(b'entire CR3 fixture'));self.ingest()
        self.assertEqual(self.lib.rows('SELECT * FROM assets')[0]['bytes'],18)

    def test_interrupted_formats_reconnect_full_retry_and_safe_cleanup(self):
        cases=[('IMG_2001.CR3','IMG_2001_a1.CR3',262144),
               ('IMG_2002.CRM','IMG_2002_b2.CRM',262144),
               ('DSC_2001.NEV','DSC_2001.NEV',262144),
               ('IMG_2003.CR3','IMG_2003_a1.CR3',0)]
        for name,retry_name,size in cases:
            with self.subTest(name=name):
                c=self.client(); prefix=(name.encode()*30000)[:size]
                data=prefix+b'complete tail '+name.encode()
                stream=c.transfercmd('STOR '+name)
                try:
                    if prefix:
                        stream.sendall(prefix)
                        # Buffered disk writes may retain a tail until close.
                        # Wait for receipt by the server, then reset the stream;
                        # the registered closed fragment is checked below.
                        def received_prefix():
                            for channel in list(self.receiver.server.ioloop.socket_map.values()):
                                file_obj=getattr(channel,'file_obj',None)
                                if (file_obj and Path(file_obj.name).name==name
                                        and getattr(channel,'tot_bytes_received',0)==size):
                                    return True
                            return False
                        self.wait_for(received_prefix)
                finally:
                    stream.setsockopt(socket.SOL_SOCKET,socket.SO_LINGER,struct.pack('ii',1,0))
                    stream.close()
                with self.assertRaises(ftplib.error_temp):c.voidresp()
                c.close()
                self.wait_for(lambda:len(self.lib.rows("SELECT * FROM fragments WHERE name=? AND status='pending'",(name,)))==1)
                fragment=self.lib.rows("SELECT * FROM fragments WHERE name=? AND status='pending'",(name,))[0]
                self.assertEqual(fragment['bytes'],size)
                self.assertEqual(fragment['sha'],hashlib.sha256(prefix).hexdigest())
                self.assertEqual(self.lib.rows("SELECT * FROM assets WHERE name=?",(name,)),[])
                # Receiver restart models server downtime, not camera power cycling.
                self.receiver.stop();self.receiver.start('127.0.0.1',0)
                c=self.client(ExtendedPassiveFTP)
                c.storbinary('STOR '+retry_name,io.BytesIO(data));self.ingest()
                cleaned=self.lib.fragments.cleanup();self.assertEqual(len(cleaned),1)
                self.assertFalse(list((self.lib.root/'inbox').rglob(name)))
                c.storbinary('STOR '+retry_name,io.BytesIO(data));self.ingest()
                assets=self.lib.rows('SELECT * FROM assets WHERE name=?',(retry_name,))
                self.assertEqual(len(assets),1);self.assertEqual(digest(assets[0]['path']),hashlib.sha256(data).hexdigest())
                c.quit()

    def test_two_clients_same_names_and_50_file_batch_preserve_every_payload(self):
        a,b=self.client(),self.client(ExtendedPassiveFTP)
        da,db=b'camera A different RAW',b'camera B different RAW'
        sa=a.transfercmd('STOR IMG_0001.CR3');sb=b.transfercmd('STOR IMG_0001.CR3')
        sa.sendall(da);sb.sendall(db);sa.close();sb.close();a.voidresp();b.voidresp();self.ingest()
        expected={hashlib.sha256(x).hexdigest() for x in (da,db)}
        for i in range(50):
            data=('batch generated NEF %d'%i).encode();expected.add(hashlib.sha256(data).hexdigest())
            (a if i%2 else b).storbinary('STOR DSC_%04d.NEF'%i,io.BytesIO(data));self.ingest()
        rows=self.lib.rows('SELECT * FROM assets');self.assertEqual(len(rows),52)
        self.assertEqual({digest(r['path']) for r in rows},expected)
        self.assertEqual(len(self.lib.rows("SELECT * FROM assets WHERE name='IMG_0001.CR3'")),2)
        with self.assertRaises(ftplib.error_perm):a.delete('IMG_0001.CR3')
        self.assertEqual({digest(r['path']) for r in rows},expected)

    def test_canon_suffix_needs_unique_matching_verified_original(self):
        def fragment(name,body):
            p=self.lib.root/'inbox'/uuid.uuid4().hex/('transfer-'+uuid.uuid4().hex)/name
            p.parent.mkdir(parents=True);p.write_bytes(body);self.lib.fragments.register_closed(p);return p
        def upload(name,body):
            c=self.client();c.storbinary('STOR '+name,io.BytesIO(body));self.ingest();c.quit()
        # Ambiguous nonzero prefixes and zero fragments are retained.
        for name,prefix in [('IMG_3001',b'shared'),('IMG_3002',b'')]:
            p=fragment(name+'.CR3',prefix)
            upload(name+'_a1.CR3',prefix+b'A');upload(name+'_b2.CR3',prefix+b'B')
            self.assertEqual(self.lib.fragments.cleanup(),[]);self.assertTrue(p.exists())
        mismatch=fragment('IMG_3003.CR3',b'wrong')
        upload('IMG_3003_a1.CR3',b'correct full file')
        self.assertEqual(self.lib.fragments.cleanup(),[]);self.assertTrue(mismatch.exists())
        altered=fragment('IMG_3004.CR3',b'prefix')
        upload('IMG_3004_a1.CR3',b'prefix and tail');altered.write_bytes(b'edited')
        self.assertEqual(self.lib.fragments.cleanup(),[]);self.assertTrue(altered.exists())
        # Similar names aren't evidence of a retry.
        for suffix in ('_ab1','_a','_(0)','_a1_extra'):
            p=fragment('IMG_3005'+suffix+'.CR3',b'prefix')
            upload('IMG_3005_a1.CR3',b'prefix and tail')
            self.assertEqual(self.lib.fragments.cleanup(),[]);self.assertTrue(p.exists())
        for a in self.lib.rows('SELECT * FROM assets'):self.assertEqual(digest(a['path']),a['sha'])
