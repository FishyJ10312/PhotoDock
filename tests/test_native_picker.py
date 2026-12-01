import json
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error
from pathlib import Path
from unittest.mock import patch
from core import Library
from native_picker import NativeFolderPicker
from app import make_server
from receiver import Receiver


def wait(predicate):
    deadline=time.monotonic()+4
    while not predicate():
        if time.monotonic()>deadline:raise AssertionError('worker did not finish')
        time.sleep(.01)


class NativePickerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name).resolve();self.lib=Library(self.root/'data');self.picker=NativeFolderPicker(self.lib)
        self.folder=self.root/'new folder';self.folder.mkdir();(self.folder/'keep.jpg').write_bytes(b'original')
        self.release=threading.Event();self.started=threading.Event();self.result={'path':str(self.folder)};self.returncode=0
    def tearDown(self):
        self.release.set();self.lib.close();self.temp.cleanup()
    def process(self,*args,**kwargs):
        test=self
        class Process:
            returncode=None
            def communicate(self,timeout=None):
                test.started.set();test.release.wait(3);self.returncode=test.returncode;return json.dumps(test.result),''
            def poll(self):return self.returncode
            def terminate(self):test.returncode=-15;test.release.set()
            def kill(self):test.returncode=-9;test.release.set()
        return Process()
    def start(self,key='a'*32,target='library'):
        return self.picker.start({'id':key,'target':target,'path':str(self.folder)})
    def done(self,key='a'*32):
        wait(lambda:self.picker.status({'id':key})['status']!='running');return self.picker.status({'id':key})
    def test_selection_read_only_idempotent_and_registered_until_worker_exits(self):
        before=self.lib.config_path.read_bytes()
        with patch('native_picker.sys.platform','darwin'),patch('native_picker.subprocess.Popen',side_effect=self.process) as process:
            # Mock only path probe because subprocess is module-shared in Python.
            with patch.object(self.lib,'_storage_process',return_value={'library':str(self.folder)}):
                self.start();self.started.wait(2);self.assertTrue(any(k.startswith('native-folder:') for k in self.lib.task_threads))
                self.start();self.assertEqual(process.call_count,1);self.release.set();result=self.done()
                self.assertEqual(result['status'],'done');self.assertEqual(result['result']['path'],str(self.folder));self.start();self.assertEqual(process.call_count,1)
        self.assertEqual(self.lib.config_path.read_bytes(),before);self.assertEqual((self.folder/'keep.jpg').read_bytes(),b'original')
    def test_cancel_reaps_child_and_second_window_is_rejected(self):
        with patch('native_picker.sys.platform','darwin'),patch('native_picker.subprocess.Popen',side_effect=self.process):
            self.start();self.started.wait(2)
            with self.assertRaisesRegex(ValueError,'已经打开'):self.start('b'*32)
            self.picker.cancel({'id':'a'*32});self.assertEqual(self.done()['status'],'cancelled')
            wait(lambda:not any(k.startswith('native-folder:') for k in self.lib.task_threads))
    def test_native_cancel_does_not_probe_or_write(self):
        self.result={'cancelled':True};self.release.set()
        with patch('native_picker.sys.platform','darwin'),patch('native_picker.subprocess.Popen',side_effect=self.process),patch.object(self.lib,'_storage_process') as probe:
            self.start();self.assertEqual(self.done()['status'],'cancelled');probe.assert_not_called()
    def test_protected_and_overlapping_destinations_are_rejected(self):
        self.release.set();self.result={'path':self.lib.config['library']}
        with patch('native_picker.sys.platform','darwin'),patch('native_picker.subprocess.Popen',side_effect=self.process),patch.object(self.lib,'_storage_process',return_value={'nas':self.lib.config['library']}):
            self.start(target='nas');self.assertEqual(self.done()['status'],'error');self.assertIn('嵌套',self.done()['error'])
    def test_system_failure_is_reported_without_changing_settings(self):
        before=self.lib.config_path.read_bytes();self.returncode=1;self.release.set()
        with patch('native_picker.sys.platform','darwin'),patch('native_picker.subprocess.Popen',side_effect=self.process):
            self.start();self.assertEqual(self.done()['status'],'error')
        self.assertEqual(before,self.lib.config_path.read_bytes())
    def test_source_selection_only_browses_and_never_changes_storage(self):
        before=self.lib.config_path.read_bytes();self.release.set()
        with patch('native_picker.sys.platform','darwin'),patch('native_picker.subprocess.Popen',side_effect=self.process),patch.object(self.lib,'_storage_process',return_value={'path':str(self.folder)}) as probe:
            self.start(target='source');self.assertEqual(self.done()['status'],'done')
            self.assertEqual(probe.call_args.args[0]['action'],'browse');self.assertEqual(probe.call_args.args[0]['target'],'relink')
        self.assertEqual(before,self.lib.config_path.read_bytes());self.assertEqual((self.folder/'keep.jpg').read_bytes(),b'original')
    def test_timeout_reaps_child_and_does_not_retry_or_probe(self):
        class Process:
            returncode=None
            calls=0
            def communicate(self,timeout=None):
                self.calls+=1
                if self.calls==1:raise subprocess.TimeoutExpired('panel',180)
                return '',''
            def kill(self):self.returncode=-9
            def poll(self):return self.returncode
        process=Process();before=self.lib.config_path.read_bytes()
        with patch('native_picker.sys.platform','darwin'),patch('native_picker.subprocess.Popen',return_value=process) as create,patch.object(self.lib,'_storage_process') as probe:
            self.start();self.assertEqual(self.done()['status'],'error');self.assertIn('超时',self.done()['error']);self.assertEqual(process.returncode,-9);self.assertEqual(create.call_count,1);probe.assert_not_called()
        self.assertEqual(before,self.lib.config_path.read_bytes())
    def test_unsupported_and_invalid_requests_never_open_gui(self):
        with patch('native_picker.sys.platform','linux'),patch('native_picker.subprocess.Popen') as process:
            self.assertEqual(self.start(),{'unsupported':True})
            for body in ({'id':'x','target':'library'},{'id':'a'*32,'target':'password'},{'id':'a'*32,'target':'library','path':'relative'}):
                with self.assertRaises(ValueError):self.picker.start(body)
            process.assert_not_called()


class PickerHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.lib=Library(Path(self.temp.name)/'data')
        self.server=make_server(self.lib,Receiver(self.lib),0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base='http://127.0.0.1:'+str(self.server.server_port)
        with urllib.request.urlopen(self.base) as response:
            self.token=response.read().decode().split('name="photodock-token" content="')[1].split('"')[0]
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.lib.close();self.temp.cleanup()
    def post(self,path,body,token=None):
        request=urllib.request.Request(self.base+path,json.dumps(body).encode(),headers={'X-PhotoDock-Token':token or ''},method='POST')
        with urllib.request.urlopen(request) as response:return json.load(response)
    def test_local_token_is_required_before_start_status_or_cancel(self):
        with patch.object(NativeFolderPicker,'start') as start,patch.object(NativeFolderPicker,'status') as status,patch.object(NativeFolderPicker,'cancel') as cancel:
            for path in ('/api/folders/pick','/api/folders/pick/status','/api/folders/pick/cancel'):
                with self.subTest(path=path),self.assertRaises(urllib.error.HTTPError) as error:self.post(path,{'id':'a'*32})
                self.assertEqual(error.exception.code,403)
            start.assert_not_called();status.assert_not_called();cancel.assert_not_called()
    def test_authorized_picker_dispatches_without_saving_configuration(self):
        before=self.lib.config_path.read_bytes()
        with patch.object(NativeFolderPicker,'start',return_value={'unsupported':True}) as start:
            self.assertEqual(self.post('/api/folders/pick',{'target':'library','id':'a'*32},self.token),{'unsupported':True});self.assertEqual(start.call_count,1)
        self.assertEqual(before,self.lib.config_path.read_bytes())
    def test_receipt_routes_validate_dates_and_keep_state_contract(self):
        state=json.load(urllib.request.urlopen(self.base+'/api/state'));self.assertEqual(state['receipt_days'],[]);self.assertEqual(state['receipts'],[])
        empty=json.load(urllib.request.urlopen(self.base+'/api/receipts?day=2026-11-14'));self.assertEqual(empty['rows'],[])
        for query in ('day=bad','day=2026-11-14&day=2026-11-13','day=2026-11-14&before=1'):
            with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(self.base+'/api/receipts?'+query)
            self.assertEqual(error.exception.code,400)
