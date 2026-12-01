import io,sys,tempfile,threading,unittest,uuid
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PIL import Image
from core import Library,digest
from import_service import ImportService
from sony_sdk import SDKError
from tests.test_import_service import FakeSony,wait_for

class ImportHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name).resolve();self.lib=Library(self.root/'data')
        self.sony=FakeSony();self.service=ImportService(self.lib,self.sony)
    def tearDown(self):
        self.service.close();self.lib.close();self.temp.cleanup()
    def test_guard_rejects_replaced_parent_and_keeps_unrelated_file(self):
        folder=self.lib.root/'inbox'/('import-'+uuid.uuid4().hex);folder.mkdir()
        owned=folder/'owned.part';owned.write_bytes(self.sony.body)
        fs=owned.stat();ds=folder.stat();guard={'parent':(ds.st_dev,ds.st_ino),'file':(fs.st_dev,fs.st_ino),'bytes':fs.st_size,'sha':digest(owned)}
        old=folder.with_name(folder.name+'-old');folder.rename(old);folder.mkdir();owned.write_bytes(self.sony.body2)
        with self.assertRaisesRegex(ValueError,'目录已变化'):self.lib.enqueue(owned,'TEST.JPG','generated guarded copy',source_guard=guard)
        self.assertEqual(owned.read_bytes(),self.sony.body2)
        self.assertEqual((old/'owned.part').read_bytes(),self.sony.body)
        self.assertEqual(self.lib.rows('SELECT * FROM assets'),[])
    def test_guarded_receipt_failure_retains_full_copy_and_metadata_for_restart(self):
        self.lib.stop.set();self.lib.backup_wake.set();self.lib.thread.join();self.lib.backup_thread.join()
        folder=self.lib.root/'inbox'/('import-'+uuid.uuid4().hex);folder.mkdir();owned=folder/'owned.part';owned.write_bytes(b'generated opaque video')
        fs=owned.stat();ds=folder.stat();guard={'parent':(ds.st_dev,ds.st_ino),'file':(fs.st_dev,fs.st_ino),'bytes':fs.st_size,'sha':digest(owned)}
        metadata={'captured':'2020-07-08T12:13:14+11:00','layout':'date_media','library':self.lib.config['library'],'date_source':'generated.Sony.XML'}
        original=self.lib.execute
        def fail_receipt(sql,params=()):
            if sql.startswith('INSERT INTO receipts'):raise OSError('generated database failure')
            return original(sql,params)
        with patch.object(self.lib,'execute',fail_receipt):
            with self.assertRaises(OSError):self.lib.enqueue(owned,'VIDEO.MP4','generated guarded copy',metadata,guard)
        self.assertTrue(owned.is_file());self.assertEqual(len(list((self.lib.root/'spool').glob('*.receipt.json'))),1)
        self.service.close();self.lib.close();self.lib=Library(self.root/'data');self.service=ImportService(self.lib,self.sony)
        wait_for(lambda:len(self.lib.rows('SELECT * FROM assets'))==1)
        asset=self.lib.rows('SELECT * FROM assets')[0]
        self.assertEqual(Path(asset['path']).parent,Path(self.lib.config['library'])/'2020'/'2020-07-08'/'Videos')
        self.assertEqual(asset['captured'],metadata['captured'])
        self.assertEqual(Path(asset['path']).read_bytes(),b'generated opaque video')
    def test_cancelled_sdk_job_stays_cancelled_and_owned_partial_cleaned(self):
        entered=threading.Event()
        def blocking_download(entry,dest,auth,cancel):
            dest.write_bytes(b'partial');entered.set();cancel.wait(5);raise SDKError('cancelled','cancelled')
        self.sony.download=blocking_download
        sid=self.service.scan({'backend':'sony','source':'usb:fake','scope':'all','protected_only':True})['scan_id']
        wait_for(lambda:self.service.scans[sid]['status']=='ready')
        tid=self.service.start({'scan_id':sid,'watch':True})['id'];self.assertTrue(entered.wait(5))
        self.service.control({'id':tid,'action':'cancel'})
        wait_for(lambda:not self.service.threads[tid].is_alive())
        self.assertEqual(self.lib.rows('SELECT status FROM import_tasks WHERE id=?',(tid,))[0]['status'],'cancelled')
        self.assertEqual(list((self.lib.root/'inbox').glob('import-*')),[])
        self.assertEqual(self.lib.rows('SELECT * FROM assets'),[])
    def test_start_and_resume_fresh_scan_respects_changed_selection(self):
        sid=self.service.scan({'backend':'sony','source':'usb:fake','scope':'all','protected_only':True})['scan_id']
        wait_for(lambda:self.service.scans[sid]['status']=='ready')
        original=self.sony.scan
        def changed(*args):
            entries=original(*args)
            for entry in entries:entry['protected']=False
            return entries
        self.sony.scan=changed
        tid=self.service.start({'scan_id':sid})['id']
        wait_for(lambda:self.lib.rows('SELECT status FROM import_tasks WHERE id=?',(tid,))[0]['status']=='done')
        self.assertEqual(self.sony.downloads,0)
        self.assertEqual(self.lib.rows('SELECT * FROM assets'),[])

if __name__=='__main__':unittest.main()
