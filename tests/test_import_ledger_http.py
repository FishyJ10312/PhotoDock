"""Session-guarded read-only task records; isolated generated files only."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from tests.loopback_http import urlopen
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PIL import Image
import app
from core import Library,digest
from import_service import ImportService
from receiver import Receiver


class NoDevices:
    def available(self):return {'available':False,'fixture':True}
    def discover(self):raise AssertionError('Details cannot discover hardware')
    def scan(self,*args):raise AssertionError('Details cannot scan hardware')
    def download(self,*args):raise AssertionError('Details cannot download hardware')


class ImportLedgerHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name).resolve()
        self.lib=Library(self.root/'data')
        self.service=ImportService(self.lib,NoDevices(),card_runner=lambda *a,**k:(_ for _ in ()).throw(AssertionError('No card operation')))
        self.tid='a'*32;self.receipt='b'*32
        stream=io.BytesIO();Image.new('RGB',(35,25),'green').save(stream,'JPEG');body=stream.getvalue()
        self.original=Path(self.lib.config['library'])/'2020-07-08'/'Photos'/'GENERATED.JPG'
        self.original.parent.mkdir(parents=True);self.original.write_bytes(body)
        self.sha=hashlib.sha256(body).hexdigest()
        self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,source,kind) VALUES(?,?,?,?,?,?,?,?)',
            ('d'*32,self.sha,self.original.name,str(self.original),len(body),'2020-07-08','Generated fixture','photo'))
        filters={'scope':'all','day':'2020-07-08','media':'all','min_rating':0,'protected_only':False}
        keys=['generated-first','generated-second','generated-receipt','generated-pending']
        manifest={'identity':{'private_camera':'MUST_NOT_LEAK'},'selection':{'mode':'fixed','keys':keys,'excluded_count':7,'review_total':11}}
        self.lib.execute('INSERT INTO import_tasks VALUES(?,?,?,?,?,?,?,?,?,?)',
            (self.tid,'sony','usb:generated-fixture',json.dumps(filters),self.lib.config['library'],json.dumps(manifest),'paused',0,'2020-07-08',''))
        self.lib.execute('INSERT INTO receipts(id,name,stage,source,status,error,created) VALUES(?,?,?,?,?,?,?)',
            (self.receipt,'VIDEO.MP4','/GENERATED_UNREADABLE_STAGE','Generated fixture','error','GENERATED_ARCHIVE_FAILURE','2020-07-08'))
        for index,(key,status,kind,size,slot,captured) in enumerate([
                (keys[0],'done','photo',len(body),1,'2020-07-08T12:13:14'),
                (keys[1],'error','photo',len(body),2,None),
                (keys[2],'archiving','video',10,1,'2020-07-08T12:13:15'),
                (keys[3],'queued','photo',20,1,None)]):
            entry={'source_key':key,'name':'SAME.JPG' if index<2 else 'VIDEO.MP4' if kind=='video' else 'PENDING.JPG',
                   'kind':kind,'bytes':size,'slot':slot,'captured':captured,'rating':4,'protected':True,
                   'locator':'MUST_NOT_LEAK','auth':{'password':'MUST_NOT_LEAK'},'source_identity':{'path':'MUST_NOT_LEAK'}}
            self.lib.execute('INSERT INTO import_items(task_id,source_key,entry,status,receipt_id,sha,error) VALUES(?,?,?,?,?,?,?)',
                (self.tid,key,json.dumps(entry),status,self.receipt if index==2 else '',self.sha if index<2 else '',
                 'GENERATED_ITEM_FAILURE' if index==1 else ''))
        with patch.object(app,'ImportService',return_value=self.service):
            self.server=app.make_server(self.lib,Receiver(self.lib),0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.url='http://127.0.0.1:'+str(self.server.server_port)
        with urlopen(self.url) as response:
            self.token=response.read().decode().split('name="photodock-token" content="')[1].split('"')[0]
        self.before=self.records();self.settings=digest(self.lib.config_path);self.original_sha=digest(self.original)

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join()
        self.service.close();self.lib.close();self.temp.cleanup()

    def records(self):
        return {table:self.lib.rows('SELECT * FROM '+table+' ORDER BY rowid')
                for table in ('import_tasks','import_items','assets','receipts','events','jobs')}

    def post(self,body,token=True,host=None):
        headers={'Content-Type':'application/json'}
        if token:headers['X-PhotoDock-Token']=self.token
        if host:headers['Host']=host
        request=urllib.request.Request(self.url+'/api/imports/task_entries',json.dumps(body).encode(),headers=headers,method='POST')
        with urlopen(request) as response:return json.load(response)

    def assert_unchanged(self):
        self.assertEqual(self.records(),self.before)
        self.assertEqual(digest(self.lib.config_path),self.settings)
        self.assertEqual(digest(self.original),self.original_sha)
        self.assertFalse(self.lib.db.in_transaction)
        self.assertEqual(self.lib.task_threads,{})
        self.assertEqual(self.service.scans,{})

    def test_existing_paused_task_read_is_bounded_and_does_not_reconnect(self):
        for mode in ('all','unfinished','completed','error'):
            result=self.post({'id':self.tid,'filter':mode,'page_size':2})
            self.assertLessEqual(len(result['entries']),2)
            self.assertEqual(result['task']['id'],self.tid)
            self.assertEqual(result['task']['selection_mode'],'fixed')
            self.assertEqual(result['task']['excluded_count'],7)
            self.assertEqual(result['summary']['selected_total'],4)
            self.assertEqual(result['summary']['done'],1)
            self.assertEqual(result['summary']['failed'],1)
            self.assertEqual(result['summary']['error_count'],2)
            self.assertNotIn('MUST_NOT_LEAK',json.dumps(result))
        self.assert_unchanged()

    def test_same_name_two_slots_remain_distinct_and_failed_sha_is_not_a_success_location(self):
        result=self.post({'id':self.tid})
        entries=result['entries'];self.assertEqual(len(entries),4)
        pair=entries[:2];self.assertEqual([row['name'] for row in pair],['SAME.JPG']*2)
        self.assertEqual([row['slot'] for row in pair],[1,2])
        self.assertNotEqual(pair[0]['source_key'],pair[1]['source_key'])
        self.assertEqual(pair[0]['archive_path'],str(self.original))
        self.assertIsNone(pair[1]['archive_path'])
        self.assertIsNone(pair[1]['captured'])
        need=self.post({'id':self.tid,'filter':'error'})
        self.assertEqual(need['total'],2)
        row=next(row for row in need['entries'] if row['status']=='archiving')
        self.assertEqual(row['receipt_status'],'error');self.assertIn('GENERATED_ARCHIVE_FAILURE',row['error'])
        self.assertIsNone(row['archive_path'])
        self.assert_unchanged()

    def test_details_do_not_reopen_or_stat_archive_media(self):
        real_open=Path.open;real_stat=Path.stat
        original=self.original
        def opened(path,*args,**kwargs):
            if path==original:raise AssertionError('Records must not read original media')
            return real_open(path,*args,**kwargs)
        def stated(path,*args,**kwargs):
            if path==original:raise AssertionError('Records must not claim a fresh disk check')
            return real_stat(path,*args,**kwargs)
        with patch.object(Path,'open',opened),patch.object(Path,'stat',stated):
            self.assertEqual(self.post({'id':self.tid,'filter':'completed'})['total'],1)
        self.assert_unchanged()

    def test_session_and_host_guards_precede_reading_task_records(self):
        for token,host in ((False,None),(True,'photodock.invalid')):
            with self.assertRaises(urllib.error.HTTPError) as error:self.post({'id':self.tid},token=token,host=host)
            self.assertEqual(error.exception.code,403)
        self.assert_unchanged()

    def test_bad_id_filter_and_numeric_parameters_are_400_without_writes(self):
        for body in ({'id':'../escape'},{'id':'f'*32},{'id':self.tid,'page':True},
                     {'id':self.tid,'page':-1},{'id':self.tid,'page_size':101},
                     {'id':self.tid,'page_size':False},{'id':self.tid,'filter':'DROP TABLE assets'}):
            with self.subTest(body=body):
                with self.assertRaises(urllib.error.HTTPError) as error:self.post(body)
                self.assertEqual(error.exception.code,400)
        self.assert_unchanged()

    def test_details_script_and_dialog_are_available_without_device_access(self):
        with urlopen(self.url+'/import_details.js') as response:
            self.assertIn('PhotoDockImportDetails',response.read().decode())
        with urlopen(self.url) as response:
            self.assertIn('import-details-dialog',response.read().decode())
        self.assert_unchanged()


if __name__=='__main__':unittest.main()
