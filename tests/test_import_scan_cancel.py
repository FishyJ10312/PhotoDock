"""Preview cancellation with generated sources and isolated local workers.

No physical camera/card, private photo, production service or training is used.
Cancelling a preview never cancels an already-authorized import task.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parent))
from app import make_server
from core import ClosingError, Library, digest
from import_service import ImportService
from receiver import Receiver
from sony_sdk import SDKError
from test_import_service import FakeSony, image_bytes, wait_for


PRIVATE_AUTH='GENERATED_PREVIEW_AUTH_NEVER_PUBLIC'


class ScanCancelFixtures(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name).resolve()
        self.source=self.root/'generated-card'
        self.source.mkdir()
        (self.source/'TEST.JPG').write_bytes(image_bytes())
        self.before={p.name:digest(p) for p in self.source.iterdir()}
        self.lib=Library(self.root/'data')
        self.settings_before=digest(self.lib.config_path)
        self.camera=FakeSony()
        self.service=ImportService(self.lib,self.camera)
        self.releases=[]

    def tearDown(self):
        self.service.close()
        for event in self.releases:event.set()
        result=self.lib.close()
        self.assertTrue(result['closed'],result)
        self.assert_source_unchanged()
        self.temp.cleanup()

    def assert_source_unchanged(self):
        self.assertEqual(self.before,{p.name:digest(p) for p in self.source.iterdir()})
        self.assertEqual(digest(self.lib.config_path),self.settings_before)

    def body(self,backend='sony'):
        return {'backend':backend,'source':str(self.source) if backend=='card' else 'usb:fake',
                'scope':'all','auth':{'username':'generated','password':PRIVATE_AUTH,'fingerprint':'verified'}}

    def scan(self):
        sid=self.service.scan(self.body())['scan_id']
        wait_for(lambda:self.preview(sid)['status']=='ready' and not self.preview(sid)['worker_active'])
        return sid

    def preview(self,sid):
        return next(record for record in self.service.state()['scans'] if record['scan_id']==sid)

    def terminal(self,sid):
        wait_for(lambda:self.preview(sid)['status']=='cancelled' and not self.preview(sid)['worker_active'])

    def block_scan(self,backend='sony',error=False):
        entered,release=threading.Event(),threading.Event()
        self.releases.append(release)
        original=self.camera.scan
        def blocked(*args):
            entered.set()
            if not release.wait(8):raise TimeoutError('generated scan gate timed out')
            if error:
                raise SDKError(PRIVATE_AUTH+' ignored late failure','authentication_failed',
                               {'private':PRIVATE_AUTH})
            return original(*args)
        if backend=='sony':
            self.camera.scan=blocked
        else:
            def card_runner(action,payload,cancel=None,timeout=None):
                if action!='scan':raise AssertionError('a cancelled preview must not copy')
                entries=blocked('usb:fake',{},cancel)
                identity={'path':str(self.source),'device':self.source.stat().st_dev,'inode':self.source.stat().st_ino}
                for entry in entries:entry['source_identity']=identity
                return {'entries':entries,'selected':entries,'source_identity':identity,'warnings':[]}
            self.service.card_runner=card_runner
        return entered,release,original

    def assert_sealed(self,sid,active):
        record=self.preview(sid)
        self.assertEqual(record['status'],'cancelling' if active else 'cancelled')
        self.assertEqual(record['worker_active'],active)
        self.assertFalse(record['can_cancel'])
        self.assertEqual(record['entries'],[])
        self.assertEqual(record['summary'],{})
        self.assertEqual(record['error'],'')
        self.assertEqual(record['details'],{})
        self.assertNotIn(sid,self.service.auth)
        with self.assertRaises(ValueError):self.service.entries({'scan_id':sid})
        with self.assertRaises(ValueError):self.service.start({'scan_id':sid})
        self.assertNotIn(PRIVATE_AUTH,json.dumps(self.service.state()))


class ImportScanCancelTests(ScanCancelFixtures):
    def test_cancel_immediately_seals_preview_idempotently_and_waits_for_worker(self):
        previous=self.scan()
        entered,release,_=self.block_scan()
        sid=self.service.scan(self.body())['scan_id']
        self.assertTrue(entered.wait(5))
        self.assertTrue(self.preview(sid)['can_cancel'])
        for _ in range(2):
            result=self.service.cancel_scan({'scan_id':sid})
            self.assertEqual(result,{'scan_id':sid,'status':'cancelling','worker_active':True,'can_cancel':False})
        self.assertTrue(self.service.cancels[sid].is_set())
        self.assert_sealed(sid,True)
        self.assertEqual(self.service.state()['activity'],{'scans':1,'tasks':0})
        with self.assertRaises(ValueError):self.service.scan(self.body())
        with self.assertRaises(ValueError):self.service.start({'scan_id':previous})
        release.set()
        self.terminal(sid)
        self.assert_sealed(sid,False)
        self.assertEqual(self.service.cancel_scan({'scan_id':sid})['status'],'cancelled')
        self.assertEqual(self.lib.rows('SELECT * FROM import_tasks'),[])
        self.assertEqual(self.lib.rows('SELECT * FROM assets'),[])
        self.assertEqual(self.service.state()['activity'],{'scans':0,'tasks':0})
        self.camera.scan=FakeSony.scan.__get__(self.camera,FakeSony)
        self.assertNotEqual(self.scan(),sid)

    def test_ignored_cancel_late_success_and_error_never_publish_manifest(self):
        for backend in ('sony','card'):
            for late_error in (False,True):
                with self.subTest(backend=backend,late_error=late_error):
                    entered,release,original=self.block_scan(backend,late_error)
                    sid=self.service.scan(self.body(backend))['scan_id']
                    self.assertTrue(entered.wait(5))
                    self.service.cancel_scan({'scan_id':sid})
                    release.set()
                    self.terminal(sid)
                    self.assert_sealed(sid,False)
                    self.camera.scan=original
        self.assertEqual(self.lib.rows('SELECT * FROM receipts'),[])

    def test_cancel_before_target_enters_does_not_read_source(self):
        entered,release=threading.Event(),threading.Event()
        self.releases.append(release)
        original=self.service._scan_task
        def pending(sid,cancel):
            entered.set()
            release.wait(8)
            original(sid,cancel)
        with patch.object(self.service,'_scan_task',pending):
            sid=self.service.scan(self.body())['scan_id']
            self.assertTrue(entered.wait(5))
            self.service.cancel_scan({'scan_id':sid})
            self.assertEqual(self.camera.calls,0)
            self.assert_sealed(sid,True)
            release.set()
            self.terminal(sid)
        self.assertEqual(self.camera.calls,0)
        self.assert_sealed(sid,False)

    def test_ready_but_registered_worker_cannot_start_and_can_be_revoked(self):
        returned,release=threading.Event(),threading.Event()
        self.releases.append(release)
        original=self.service._scan_task
        def finishing(sid,cancel):
            original(sid,cancel)
            returned.set()
            release.wait(8)
        with patch.object(self.service,'_scan_task',finishing):
            sid=self.service.scan(self.body())['scan_id']
            self.assertTrue(returned.wait(5))
            self.assertEqual(self.preview(sid)['status'],'ready')
            self.assertTrue(self.preview(sid)['worker_active'])
            with self.assertRaises(ValueError):self.service.start({'scan_id':sid})
            with self.assertRaises(ValueError):self.service.scan(self.body())
            self.assertEqual(self.service.cancel_scan({'scan_id':sid})['status'],'cancelling')
            self.assert_sealed(sid,True)
            release.set()
            self.terminal(sid)
        self.assert_sealed(sid,False)

    def test_ready_preview_cancel_is_terminal_without_touching_generated_source(self):
        sid=self.scan()
        self.assertTrue(self.preview(sid)['can_cancel'])
        result=self.service.cancel_scan({'scan_id':sid})
        self.assertEqual(result,{'scan_id':sid,'status':'cancelled','worker_active':False,'can_cancel':False})
        self.assert_sealed(sid,False)
        self.assertEqual(self.camera.downloads,0)
        self.assertEqual(self.lib.rows('SELECT * FROM assets'),[])

    def test_cancel_and_start_race_is_atomic_not_an_import_cancellation(self):
        for _ in range(10):
            sid=self.scan()
            gate=threading.Barrier(3)
            outcomes={}
            def invoke(key,action):
                gate.wait()
                try:outcomes[key]=action({'scan_id':sid})
                except ValueError as error:outcomes[key]=error
            with patch.object(self.service,'_launch',lambda tid:None):
                actors=[threading.Thread(target=invoke,args=('cancel',self.service.cancel_scan)),
                        threading.Thread(target=invoke,args=('start',self.service.start))]
                for actor in actors:actor.start()
                gate.wait()
                for actor in actors:actor.join(5);self.assertFalse(actor.is_alive())
            won_start=not isinstance(outcomes['start'],Exception)
            won_cancel=not isinstance(outcomes['cancel'],Exception)
            self.assertNotEqual(won_start,won_cancel)
            if won_start:
                tid=outcomes['start']['id']
                self.assertEqual(self.lib.rows('SELECT status FROM import_tasks WHERE id=?',(tid,))[0]['status'],'queued')
                self.assertEqual(self.service.auth[tid]['password'],PRIVATE_AUTH)
                self.assertFalse(self.preview(sid)['can_cancel'])
            else:self.assert_sealed(sid,False)
        self.assertEqual(self.camera.downloads,0)

    def test_created_and_completed_task_cannot_be_cancelled_via_preview(self):
        sid=self.scan()
        tid=self.service.start({'scan_id':sid})['id']
        wait_for(lambda:not self.service.threads[tid].is_alive())
        self.assertEqual(self.lib.rows('SELECT status FROM import_tasks WHERE id=?',(tid,))[0]['status'],'done')
        before=self.lib.rows('SELECT * FROM import_tasks')+self.lib.rows('SELECT * FROM import_items')
        assets=self.lib.rows('SELECT * FROM assets')
        self.assertFalse(self.preview(sid)['can_cancel'])
        with self.assertRaisesRegex(ValueError,'已创建导入任务'):self.service.cancel_scan({'scan_id':sid})
        self.assertEqual(before,self.lib.rows('SELECT * FROM import_tasks')+self.lib.rows('SELECT * FROM import_items'))
        self.assertEqual(self.service.auth[tid]['password'],PRIVATE_AUTH)
        self.assertEqual(self.lib.rows('SELECT * FROM assets'),assets)
        for asset in assets:self.assertEqual(digest(asset['path']),asset['sha'])

    def test_registered_scan_or_observer_blocks_scan_start_and_resume(self):
        task_scan=self.scan()
        with patch.object(self.service,'_launch',lambda tid:None):
            tid=self.service.start({'scan_id':task_scan})['id']
        self.service.control({'id':tid,'action':'pause'})
        unused=self.scan()
        for prefix in ('import-scan:','import-progress:'):
            with self.subTest(prefix=prefix):
                entered,release=threading.Event(),threading.Event()
                self.releases.append(release)
                def registered():
                    entered.set()
                    release.wait(8)
                thread=self.lib.start_task(registered,(),prefix+uuid.uuid4().hex)
                self.assertTrue(entered.wait(5))
                with self.assertRaises(ValueError):self.service.scan(self.body())
                with self.assertRaises(ValueError):self.service.start({'scan_id':unused})
                with self.assertRaises(ValueError):self.service.control({'id':tid,'action':'resume'})
                self.assertEqual(self.lib.rows('SELECT status FROM import_tasks WHERE id=?',(tid,))[0]['status'],'paused')
                release.set();thread.join(5);self.assertFalse(thread.is_alive())
        self.service.control({'id':tid,'action':'resume'})
        wait_for(lambda:not self.service.threads[tid].is_alive())
        self.assertEqual(self.lib.rows('SELECT status FROM import_tasks WHERE id=?',(tid,))[0]['status'],'done')

    def test_scan_startup_failure_releases_credentials_and_allows_next_scan(self):
        with patch.object(self.lib,'start_task',side_effect=RuntimeError('generated thread startup failure')):
            with self.assertRaisesRegex(RuntimeError,'generated thread startup failure'):self.service.scan(self.body())
        failed=list(self.service.scans)[-1]
        record=self.preview(failed)
        self.assertEqual(record['status'],'error')
        self.assertFalse(record['worker_active'])
        self.assertFalse(record['can_cancel'])
        self.assertNotIn(failed,self.service.auth)
        self.assertNotIn(failed,self.service.cancels)
        self.assertEqual(self.service.state()['activity'],{'scans':0,'tasks':0})
        self.assertNotEqual(self.scan(),failed)

    def test_close_revokes_preview_and_late_return_cannot_publish_ready(self):
        entered,release,_=self.block_scan()
        sid=self.service.scan(self.body())['scan_id']
        self.assertTrue(entered.wait(5))
        self.service.close()
        self.assert_sealed(sid,True)
        with self.assertRaises(ClosingError):self.service.scan(self.body())
        release.set();self.terminal(sid)
        self.assert_sealed(sid,False)

    def test_invalid_scan_ids_never_affect_an_active_preview(self):
        entered,release,_=self.block_scan()
        sid=self.service.scan(self.body())['scan_id']
        self.assertTrue(entered.wait(5))
        for value in (None,True,0,[],{},'../x','A'*32,'f'*32):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):self.service.cancel_scan({'scan_id':value})
        self.assertEqual(self.preview(sid)['status'],'scanning')
        self.assertFalse(self.service.cancels[sid].is_set())
        self.service.cancel_scan({'scan_id':sid});release.set();self.terminal(sid)

    def test_card_process_cancel_kills_owned_child_group_after_parent_exit(self):
        child_info=self.root/'generated-child-info'
        code=('import json,subprocess,sys,time\n'
              'request=json.loads(sys.stdin.read())\n'
              'child=subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)"])\n'
              'open(sys.argv[1],"w").write(str(child.pid))\n'
              'print(json.dumps({"entries":[],"selected":[],"warnings":[]}));sys.stdout.flush()\n')
        processes=[]
        original_popen=subprocess.Popen
        def owned_worker(args,**kwargs):
            self.assertTrue(kwargs['start_new_session'])
            process=original_popen([sys.executable,'-c',code,str(child_info)],**kwargs)
            processes.append(process)
            return process
        with patch('import_service.subprocess.Popen',side_effect=owned_worker):
            sid=self.service.scan(self.body('card'))['scan_id']
            wait_for(child_info.is_file)
            child_pid=int(child_info.read_text())
            wait_for(lambda:processes[0].poll() is not None)
            self.assertTrue(self.preview(sid)['worker_active'])
            started=time.monotonic()
            self.service.cancel_scan({'scan_id':sid})
            self.terminal(sid)
            self.assertLess(time.monotonic()-started,3)
            self.assertIsNotNone(processes[0].returncode)
        # Probe only the generated child PID; no system process inventory or
        # unrelated process is inspected or signalled.
        def child_running():
            try:os.kill(child_pid,0)
            except ProcessLookupError:return False
            return True
        wait_for(lambda:not child_running())
        self.assert_sealed(sid,False)
        self.assertEqual(self.lib.rows('SELECT * FROM receipts'),[])

    def test_normal_card_reply_is_reaped_without_signalling_an_exited_group(self):
        with patch('import_service.os.killpg',side_effect=AssertionError('normal reply must not signal a reaped group')):
            sid=self.service.scan(self.body('card'))['scan_id']
            wait_for(lambda:self.preview(sid)['status']=='ready' and not self.preview(sid)['worker_active'])
        self.assertEqual(self.preview(sid)['summary']['selected'],1)
        self.assertTrue(self.preview(sid)['can_cancel'])
        self.assertEqual(self.lib.rows('SELECT * FROM receipts'),[])


class ImportScanCancelHTTPTests(ScanCancelFixtures):
    def setUp(self):
        super().setUp()
        self.receiver=Receiver(self.lib)
        try:
            with patch('app.ImportService',return_value=self.service):
                self.server=make_server(self.lib,self.receiver,0)
            self.http_thread=threading.Thread(target=self.server.serve_forever,daemon=True)
            self.http_thread.start()
            self.url='http://127.0.0.1:'+str(self.server.server_port)
            with urllib.request.urlopen(self.url,timeout=5) as response:
                self.token=response.read().decode().split('name="photodock-token" content="')[1].split('"')[0]
        except Exception:
            if hasattr(self,'server'):self.server.server_close()
            super().tearDown()
            raise

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.http_thread.join(5)
        self.receiver.stop()
        super().tearDown()

    def post(self,route,body,token=True):
        headers={'Content-Type':'application/json'}
        if token:headers['X-PhotoDock-Token']=self.token
        request=urllib.request.Request(self.url+route,json.dumps(body).encode(),headers,method='POST')
        with urllib.request.urlopen(request,timeout=5) as response:return json.load(response)

    def test_authenticated_http_cancel_seals_late_results_and_is_idempotent(self):
        entered,release,_=self.block_scan()
        sid=self.post('/api/imports/scan',self.body())['scan_id']
        self.assertTrue(entered.wait(5))
        result=self.post('/api/imports/scan/cancel',{'scan_id':sid})
        self.assertEqual(result['status'],'cancelling')
        self.assertTrue(result['worker_active'])
        for route in ('/api/imports/start','/api/imports/entries'):
            with self.assertRaises(urllib.error.HTTPError) as error:self.post(route,{'scan_id':sid})
            self.assertEqual(error.exception.code,400)
        with urllib.request.urlopen(self.url+'/api/imports/state',timeout=5) as response:state=json.load(response)
        self.assertEqual(state['activity'],{'scans':1,'tasks':0})
        self.assertNotIn(PRIVATE_AUTH,json.dumps(state))
        release.set();self.terminal(sid)
        result=self.post('/api/imports/scan/cancel',{'scan_id':sid})
        self.assertEqual(result['status'],'cancelled')
        self.assertFalse(result['worker_active'])
        self.assertEqual(self.lib.rows('SELECT * FROM assets'),[])

    def test_http_auth_invalid_and_unknown_ids_do_not_cancel_preview(self):
        entered,release,_=self.block_scan()
        sid=self.post('/api/imports/scan',self.body())['scan_id']
        self.assertTrue(entered.wait(5))
        for body,token,status in (({'scan_id':sid},False,403),({'scan_id':'../x'},True,400),
                                  ({'scan_id':'f'*32},True,400),({'scan_id':[]},True,400),(None,True,400)):
            with self.subTest(body=body,token=token):
                with self.assertRaises(urllib.error.HTTPError) as error:self.post('/api/imports/scan/cancel',body,token)
                self.assertEqual(error.exception.code,status)
        self.assertFalse(self.service.cancels[sid].is_set())
        self.assertEqual(self.preview(sid)['status'],'scanning')
        self.post('/api/imports/scan/cancel',{'scan_id':sid});release.set();self.terminal(sid)


if __name__=='__main__':unittest.main()
