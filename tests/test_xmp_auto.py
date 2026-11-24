from contextlib import contextmanager
import hashlib
import json
import re
from pathlib import Path
import tempfile
import subprocess
import threading
import time
import unittest
from unittest.mock import patch
from core import Library
from review_workspace import set_rating,set_ratings,asset_info
from xmp_auto import AutoXmpService
from xmp_sync import XmpSyncService
from xmp_sidecar import parse_rating
from tests.test_xmp_sidecar import packet
from urllib.request import Request
from urllib.error import HTTPError
from tests.loopback_http import urlopen


class AutoXmpTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.lib=Library(self.root/'data');self.io=XmpSyncService(self.lib);self.auto=None;self.serial=0
    def tearDown(self):
        if self.auto:self.auto.close()
        self.io.close();self.lib.close();self.temp.cleanup()
    def asset(self,kind='raw',suffix='.ARW'):
        self.serial+=1;aid=f'{self.serial:032x}';p=self.root/(aid+suffix);content=('generated auto rating '+aid).encode();p.write_bytes(content)
        self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,preview,backup) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(aid,hashlib.sha256(content).hexdigest(),p.name,str(p),len(content),'now','2026-11-14','generated',kind,0,'disabled'));return aid,p
    def start(self):self.auto=AutoXmpService(self.lib,self.io);return self.auto
    def wait(self,aid,status='saved'):
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            rows=self.lib.rows('SELECT * FROM xmp_auto WHERE asset_id=?',(aid,))
            if rows and rows[0]['status']==status:return rows[0]
            time.sleep(.01)
        self.fail(str(rows))
    def rate(self,aid,rating):return set_rating(self.lib,dict(id=aid,rating=rating,revision=asset_info(self.lib,{'id':aid})['rating_revision']))
    def test_single_rating_automatically_saves_raw_untouched_and_keeps_develop(self):
        aid,raw=self.asset();sha=hashlib.sha256(raw.read_bytes()).hexdigest();side=raw.with_suffix('.xmp');side.write_bytes(packet());self.start();self.rate(aid,4);state=self.wait(aid)
        self.assertEqual(side.read_bytes(),packet().replace(b'Rating="2"',b'Rating="4"'));self.assertEqual(Path(state['backup']).read_bytes(),packet());self.assertEqual(hashlib.sha256(raw.read_bytes()).hexdigest(),sha)
        self.assertEqual(state['saved_revision'],asset_info(self.lib,{'id':aid})['rating_revision'])
    def test_same_value_explicit_rating_recreates_an_externally_removed_sidecar(self):
        aid,raw=self.asset();self.start();self.rate(aid,3);self.wait(aid);raw.with_suffix('.xmp').unlink();self.rate(aid,3);self.wait(aid);self.assertTrue(raw.with_suffix('.xmp').is_file())
    def test_real_library_reopen_resumes_only_durable_pending_intents(self):
        aid,raw=self.asset();self.rate(aid,3);self.io.close();self.lib.close();self.lib=Library(self.root/'data');self.io=XmpSyncService(self.lib);self.start();self.wait(aid);self.assertEqual(parse_rating(raw.with_suffix('.xmp').read_bytes())[1][0]['value'],3)
    def test_batch_queue_failure_rolls_back_all_notes_and_outbox_rows(self):
        a,p=self.asset();b,q=self.asset();from xmp_auto import enqueue
        def fail_second(lib,aid,**kw):
            if aid==b:raise RuntimeError('generated queue failure')
            return enqueue(lib,aid,**kw)
        with patch('review_workspace.enqueue_xmp',side_effect=fail_second):
            with self.assertRaises(RuntimeError):set_ratings(self.lib,dict(items=[dict(id=a,revision=0),dict(id=b,revision=0)],rating=3))
        self.assertEqual(self.lib.rows('SELECT * FROM asset_notes'),[]);self.assertEqual(self.lib.rows('SELECT * FROM xmp_auto'),[])
    def test_commit_guard_blocks_only_the_same_photo_rating(self):
        a,p=self.asset();b,q=self.asset();self.rate(a,3)
        with patch.object(AutoXmpService,'wake'):
            self.start();item=self.lib.rows('SELECT * FROM xmp_auto WHERE asset_id=?',(a,))[0];same=threading.Event();other=threading.Event()
            with self.auto._commit_guard(item):
                one=threading.Thread(target=lambda:(self.rate(a,5),same.set()));two=threading.Thread(target=lambda:(self.rate(b,4),other.set()));one.start();two.start();self.assertTrue(other.wait(1));self.assertFalse(same.wait(.05))
            self.assertTrue(same.wait(1));one.join();two.join()
    def test_client_status_and_retry_do_not_issue_write_jobs(self):
        r=subprocess.run(['node',str(Path(__file__).with_name('xmp_auto_ui.cjs'))],capture_output=True,text=True,timeout=10);self.assertEqual(r.returncode,0,r.stdout+r.stderr)
    def test_invalid_rating_id_never_allocates_a_lock_or_queue(self):
        for aid in ([],{},'bad'):
            with self.subTest(aid=aid),self.assertRaises(ValueError):set_rating(self.lib,dict(id=aid,rating=3,revision=0))
        self.assertFalse(getattr(self.lib,'_rating_guards',{}));self.assertEqual(self.lib.rows('SELECT * FROM xmp_auto'),[])
    def test_pending_intent_survives_without_a_browser_or_running_server(self):
        aid,raw=self.asset();self.rate(aid,3);self.assertFalse(raw.with_suffix('.xmp').exists());self.assertEqual(self.lib.rows('SELECT status FROM xmp_auto')[0]['status'],'pending');self.start();self.wait(aid);self.assertEqual(parse_rating(raw.with_suffix('.xmp').read_bytes())[1][0]['value'],3)
    def test_batch_queues_only_selected_and_keeps_whole_transaction_atomic(self):
        a,p=self.asset();b,q=self.asset();c,r=self.asset();self.start();set_ratings(self.lib,dict(items=[dict(id=a,revision=0),dict(id=b,revision=0)],rating=3));self.wait(a);self.wait(b);self.assertFalse(r.with_suffix('.xmp').exists());self.assertEqual(len(self.lib.rows('SELECT * FROM xmp_auto')),2)
        before=self.lib.rows('SELECT * FROM asset_notes');outbox=self.lib.rows('SELECT * FROM xmp_auto')
        with self.assertRaises(ValueError):set_ratings(self.lib,dict(items=[dict(id=a,revision=0),dict(id=c,revision=0)],rating=5))
        self.assertEqual(self.lib.rows('SELECT * FROM asset_notes'),before);self.assertEqual(self.lib.rows('SELECT * FROM xmp_auto'),outbox)
    def test_queue_failure_rolls_back_rating_in_same_transaction(self):
        aid,raw=self.asset()
        with patch('review_workspace.enqueue_xmp',side_effect=RuntimeError('generated queue failure')):
            with self.assertRaises(RuntimeError):self.rate(aid,4)
        self.assertEqual(asset_info(self.lib,{'id':aid})['rating'],0);self.assertEqual(self.lib.rows('SELECT * FROM xmp_auto'),[])
    def test_latest_rating_wins_before_real_commit_and_old_value_never_writes(self):
        aid,raw=self.asset();side=raw.with_suffix('.xmp');self.start();original=self.auto._commit_guard;seen=[]
        @contextmanager
        def intercept(item):
            seen.append(item['rating'])
            if item['rating']==3:
                self.rate(aid,5);self.assertFalse(side.exists())
            with original(item):yield
        with patch.object(self.auto,'_commit_guard',intercept):
            self.rate(aid,3);state=self.wait(aid)
        self.assertEqual(state['rating'],5);self.assertEqual(seen,[3,5]);self.assertEqual(parse_rating(side.read_bytes())[1][0]['value'],5)
    def test_rapid_updates_coalesce_to_latest_and_do_not_write_every_revision(self):
        aid,raw=self.asset();self.start()
        for value in [1,2,3,4,5]:self.rate(aid,value)
        state=self.wait(aid);self.assertEqual(state['rating'],5);self.assertEqual(parse_rating(raw.with_suffix('.xmp').read_bytes())[1][0]['value'],5);self.assertEqual(list((self.lib.root/'xmp-auto-backups').glob('**/*.xmp')),[])
    def test_explicit_zero_exports_even_when_library_was_unrated(self):
        aid,raw=self.asset();side=raw.with_suffix('.xmp');side.write_bytes(packet().replace(b'Rating="2"',b'Rating="5"'));self.start();self.rate(aid,0);self.wait(aid);self.assertIn(b'Rating="0"',side.read_bytes());self.assertEqual(asset_info(self.lib,{'id':aid})['rating_revision'],0)
    def test_idempotent_ack_does_not_rewrite_saved_sidecar(self):
        aid,raw=self.asset();self.start();saved=self.rate(aid,3);state=self.wait(aid);mtime=raw.with_suffix('.xmp').stat().st_mtime_ns
        self.assertEqual(set_rating(self.lib,dict(id=aid,revision=0,rating=3)),saved);time.sleep(.25);self.assertEqual(raw.with_suffix('.xmp').stat().st_mtime_ns,mtime);self.assertEqual(self.lib.rows('SELECT generation FROM xmp_auto')[0]['generation'],state['generation'])
    def test_bad_xmp_failure_keeps_rating_and_raw_then_retry_is_explicit(self):
        aid,raw=self.asset();side=raw.with_suffix('.xmp');side.write_bytes(b'bad generated xml');self.start();self.rate(aid,4);state=self.wait(aid,'error');self.assertEqual(asset_info(self.lib,{'id':aid})['rating'],4);self.assertEqual(side.read_bytes(),b'bad generated xml');self.assertIn('XML',state['message']);side.write_bytes(packet());self.auto.retry({'ids':[aid]});self.wait(aid);self.assertEqual(side.read_bytes(),packet().replace(b'Rating="2"',b'Rating="4"'))
    def test_partial_batch_failure_is_visible_and_does_not_stop_other_files(self):
        a,p=self.asset();b,q=self.asset();q.with_suffix('.xmp').write_bytes(b'bad');self.start();set_ratings(self.lib,dict(items=[dict(id=a,revision=0),dict(id=b,revision=0)],rating=3));self.wait(a);self.wait(b,'error');report=self.auto.status({'ids':[a,b]});self.assertEqual(report['summary']['saved'],1);self.assertEqual(report['summary']['error'],1);self.assertEqual(report['failures'][0]['asset_id'],b)
    def test_unsupported_and_offline_files_are_not_falsely_saved(self):
        a,p=self.asset(kind='image',suffix='.JPG');b,q=self.asset();q.unlink();self.start();self.rate(a,3);self.rate(b,4);self.wait(a,'unsupported');self.wait(b,'error');self.assertFalse(p.with_suffix('.xmp').exists())
    def test_existing_ratings_are_not_queued_on_upgrade_and_retry_does_not_expand(self):
        aid,raw=self.asset();self.lib.execute('INSERT INTO asset_notes VALUES(?,?,?,?)',(aid,4,1,'before upgrade'));self.start();time.sleep(.1);self.assertFalse(raw.with_suffix('.xmp').exists());self.assertEqual(self.lib.rows('SELECT * FROM xmp_auto'),[])
        with self.assertRaises(ValueError):self.auto.retry({'ids':[aid]})
    def test_interrupted_writing_recovers_only_frozen_requested_assets(self):
        aid,raw=self.asset();other,unselected=self.asset();self.rate(aid,3);self.lib.execute("UPDATE xmp_auto SET status='writing'");self.start();state=self.wait(aid);self.assertEqual(state['generation'],2);self.assertFalse(unselected.with_suffix('.xmp').exists())


class AutoXmpHTTPTests(unittest.TestCase):
    def test_rating_routes_save_without_sync_and_failures_retry_with_authentication(self):
        from app import make_server
        from receiver import Receiver
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);lib=Library(root/'data');server=make_server(lib,Receiver(lib),0,desktop_control=True)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();base='http://127.0.0.1:'+str(server.server_port)
            try:
                token=re.search(r'name="photodock-token" content="([^"]+)"',urlopen(base).read().decode())[1]
                def post(path,body,key=token):
                    return json.load(urlopen(Request(base+path,data=json.dumps(body).encode(),headers={'Content-Type':'application/json','X-PhotoDock-Token':key})))
                ids=[];paths=[]
                for n in range(1,4):
                    aid=f'{n:032x}';raw=root/(aid+'.ARW');raw.write_bytes(b'generated HTTP raw '+bytes([n]));ids.append(aid);paths.append(raw)
                    lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,preview,backup) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(aid,hashlib.sha256(raw.read_bytes()).hexdigest(),raw.name,str(raw),raw.stat().st_size,'now','2026-11-14','generated','raw',0,'disabled'))
                before=[p.read_bytes() for p in paths];paths[0].with_suffix('.xmp').write_bytes(packet());paths[1].with_suffix('.xmp').write_bytes(b'invalid generated XML')
                post('/api/review/rating',dict(id=ids[0],rating=4,revision=0))
                post('/api/review/ratings',dict(items=[dict(id=ids[1],revision=0)],rating=3))
                deadline=time.monotonic()+10
                while time.monotonic()<deadline:
                    report=post('/api/xmp-auto/status',{'ids':ids})
                    if report['summary'].get('saved')==1 and report['summary'].get('error')==1:break
                    time.sleep(.02)
                self.assertEqual(report['summary'],{'saved':1,'error':1});self.assertEqual(report['failures'][0]['asset_id'],ids[1]);self.assertFalse(paths[2].with_suffix('.xmp').exists())
                self.assertEqual(paths[0].with_suffix('.xmp').read_bytes(),packet().replace(b'Rating="2"',b'Rating="4"'))
                paths[1].with_suffix('.xmp').write_bytes(packet());post('/api/xmp-auto/retry',{'ids':[ids[1]]})
                deadline=time.monotonic()+10
                while time.monotonic()<deadline:
                    report=post('/api/xmp-auto/status',{'ids':ids})
                    if report['summary'].get('saved')==2:break
                    time.sleep(.02)
                self.assertEqual(report['summary'],{'saved':2});self.assertEqual(paths[1].with_suffix('.xmp').read_bytes(),packet().replace(b'Rating="2"',b'Rating="3"'));self.assertEqual([p.read_bytes() for p in paths],before)
                self.assertIn('AutoXmpStatus',urlopen(base+'/xmp-auto.js').read().decode())
                for route,body,key,code in [('/api/xmp-auto/status',{'ids':[]},'wrong',403),('/api/xmp-auto/retry',{'ids':[ids[2]]},token,400),('/api/xmp-auto/status',{'ids':['bad']},token,400),('/api/xmp-auto/delete',{},token,400)]:
                    with self.subTest(route=route),self.assertRaises(HTTPError) as error:post(route,body,key)
                    self.assertEqual(error.exception.code,code)
            finally:server.shutdown();server.server_close();lib.close()


if __name__=='__main__':unittest.main()
