import hashlib
import json
from pathlib import Path
import re
import tempfile
import subprocess
import threading
import time
import unittest
from unittest.mock import patch
from urllib.request import Request
from urllib.error import HTTPError
from core import Library
from receiver import Receiver
from app import make_server
from review_workspace import set_rating
from xmp_sync import XmpSyncService, SyncCancelled
from xmp_sidecar import parse_rating
from tests.test_xmp_sidecar import packet
from tests.loopback_http import urlopen


class XmpServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.lib=Library(self.root/'data');self.service=XmpSyncService(self.lib);self.serial=0
    def tearDown(self):
        self.service.close();self.lib.close();self.temp.cleanup()
    def asset(self,kind='raw',suffix='.ARW',rating=3):
        self.serial+=1;aid=f'{self.serial:032x}';path=self.root/(aid+suffix);content=('generated '+aid).encode();path.write_bytes(content)
        self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,preview,backup,camera) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(aid,hashlib.sha256(content).hexdigest(),path.name,str(path),len(content),'now','2026-11-14','generated',kind,0,'disabled','{}'))
        note=set_rating(self.lib,dict(id=aid,rating=rating,revision=0));return note,path
    def wait(self,task):
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            state=self.service.status({'id':task['id']})
            if state['status'] not in ('checking','syncing','cancelling'):return state
            time.sleep(.01)
        self.fail('task timed out')
    def plan(self,assets):return self.wait(self.service.plan({'items':[dict(id=a['id'],revision=a['rating_revision']) for a in assets]}))
    def test_mixed_batch_freezes_selection_and_preserves_all_library_records(self):
        a,p=self.asset();b,q=self.asset(rating=4);c,r=self.asset(kind='image',suffix='.JPG');q.with_suffix('.xmp').write_bytes(packet());before=self.lib.rows('SELECT * FROM assets');notes=self.lib.rows('SELECT * FROM asset_notes');settings=self.lib.config_path.read_bytes()
        plan=self.plan([a,b,c]);self.assertEqual(plan['syncable'],2);self.assertEqual(plan['skipped'],1);self.assertFalse(p.with_suffix('.xmp').exists());new,other=self.asset()
        saved=self.wait(self.service.apply({'id':plan['id']}));self.assertEqual(saved['completed'],2);self.assertEqual(saved['failed'],0);self.assertFalse(other.with_suffix('.xmp').exists());self.assertEqual(len(saved['items']),3)
        self.assertEqual(self.lib.rows('SELECT * FROM assets')[:3],before);self.assertEqual(self.lib.rows('SELECT * FROM asset_notes')[:3],notes);self.assertEqual(self.lib.config_path.read_bytes(),settings)
        self.assertEqual(self.service.apply({'id':plan['id']})['completed'],2);self.assertEqual(parse_rating(p.with_suffix('.xmp').read_bytes())[1][0]['value'],3)
        self.assertEqual(len(list(self.service.root.rglob('backups/*.xmp'))),1)
    def test_changed_local_rating_prevents_stale_export(self):
        a,p=self.asset();plan=self.plan([a]);set_rating(self.lib,dict(id=a['id'],revision=a['rating_revision'],rating=5));saved=self.wait(self.service.apply({'id':plan['id']}));self.assertEqual(saved['failed'],1);self.assertFalse(p.with_suffix('.xmp').exists())
    def test_changed_raw_association_prevents_export(self):
        a,p=self.asset();plan=self.plan([a]);self.lib.execute('UPDATE assets SET path=? WHERE id=?',(str(self.root/'moved.ARW'),a['id']));saved=self.wait(self.service.apply({'id':plan['id']}));self.assertEqual(saved['failed'],1);self.assertFalse(p.with_suffix('.xmp').exists())
    def test_restart_never_auto_resumes_writes_and_retains_report(self):
        a,p=self.asset();plan=self.plan([a]);other=XmpSyncService(self.lib);self.assertEqual(other.status({'id':plan['id']})['status'],'interrupted');self.assertFalse(p.with_suffix('.xmp').exists())
        with self.assertRaises(ValueError):other.apply({'id':plan['id']})
        self.wait(self.service.apply({'id':plan['id']}));self.assertEqual(other.status({'id':plan['id']})['completed'],1);self.assertEqual(other.latest({})['task']['id'],plan['id'])
    def test_cancel_is_a_registered_worker_and_does_not_widen_scope(self):
        a,p=self.asset()
        def blocking(t,request):
            t['cancel'].wait(5);raise SyncCancelled()
        with patch.object(self.service,'_run',blocking):
            task=self.service.plan({'items':[dict(id=a['id'],revision=a['rating_revision'])]});self.assertTrue(any(n.startswith('xmp-check:') for n in self.lib.task_threads));from desktop_runtime import DesktopRuntime;runtime=DesktopRuntime(self.lib,Receiver(self.lib),lambda:None,version='test',http_port=0);self.assertEqual(runtime.status()['other_workers'],1);self.assertTrue(runtime.status()['busy']);self.service.cancel({'id':task['id']});state=self.wait(task);self.assertEqual(state['status'],'cancelled');self.assertFalse(p.with_suffix('.xmp').exists())
    def test_invalid_ids_client_paths_duplicates_and_stale_revision_are_rejected(self):
        a,p=self.asset();item=dict(id=a['id'],revision=a['rating_revision'])
        for value in ({'items':[]},{'items':[dict(item,path='/tmp/x')]},{'items':[item,item]},{'items':[dict(item,revision=True)]},{'items':[dict(item,revision=99)]},{'items':[dict(item,id='f'*32)]}):
            with self.subTest(value=value),self.assertRaises(ValueError):self.service.plan(value)
        with self.assertRaises(ValueError):self.service.status({'id':'../../bad'})
    def test_unreadable_xmp_partial_failure_is_explicit(self):
        a,p=self.asset();b,q=self.asset();q.with_suffix('.xmp').write_bytes(b'broken xml');plan=self.plan([a,b]);self.assertEqual(plan['failed'],1);saved=self.wait(self.service.apply({'id':plan['id']}));self.assertEqual(saved['completed'],1);self.assertEqual(saved['failed'],1);self.assertEqual(q.with_suffix('.xmp').read_bytes(),b'broken xml')
    def test_journal_error_does_not_leave_a_phantom_active_task(self):
        a,p=self.asset()
        with patch.object(self.service,'_save',side_effect=OSError('generated disk full')):
            with self.assertRaises(ValueError):self.service.plan({'items':[dict(id=a['id'],revision=a['rating_revision'])]})
        self.assertEqual(self.service.tasks,{})


class XmpHTTPTests(unittest.TestCase):
    def test_client_frozen_scope_and_uncertain_reply_recovery(self):
        r=subprocess.run(['node',str(Path(__file__).with_name('xmp_sync_ui.cjs'))],capture_output=True,text=True,timeout=10)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)

    def test_authentication_routes_and_invalid_parameters(self):
        with tempfile.TemporaryDirectory() as directory:
            lib=Library(Path(directory)/'data');server=make_server(lib,Receiver(lib),0,desktop_control=True);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();base='http://127.0.0.1:'+str(server.server_port)
            try:
                token=re.search(r'name="photodock-token" content="([^"]+)"',urlopen(base).read().decode())[1]
                def post(path,body,key=token):
                    return json.load(urlopen(Request(base+path,data=json.dumps(body).encode(),headers={'Content-Type':'application/json','X-PhotoDock-Token':key})))
                self.assertEqual(post('/api/xmp-sync/latest',{}),{'task':None})
                self.assertIn('XmpSync',urlopen(base+'/xmp-sync.js').read().decode())
                for path,body,key,code in [('/api/xmp-sync/plan',{'items':[]},token,400),('/api/xmp-sync/latest',{},'wrong',403),('/api/xmp-sync/apply',{'id':{}},token,400),('/api/xmp-sync/delete',{},token,400)]:
                    with self.subTest(path=path),self.assertRaises(HTTPError) as error:post(path,body,key)
                    self.assertEqual(error.exception.code,code)
            finally:server.shutdown();server.server_close();lib.close()


if __name__=='__main__':unittest.main()
