"""Generated-only regression: atomic batch notes and independent named drafts."""
import json
import copy
import sqlite3
import subprocess
import threading
import re
import unittest
from pathlib import Path
from urllib.request import Request
from urllib.error import HTTPError
from tests.loopback_http import urlopen
from tests import test_review_workspace as fixtures
draft=fixtures.draft
from review_workspace import set_ratings,set_rating,asset_info,save_draft,get_draft
import named_drafts as drafts

class MultiWorkspaceTests(unittest.TestCase):
    setUp=fixtures.WorkspaceTests.setUp
    tearDown=fixtures.WorkspaceTests.tearDown
    def create(self,n=1):return drafts.create(self.lib,dict(id=format(9000+n,'032x'),name=f'海边 {n}',draft=draft(self.ids[:5])))
    def test_batch_cross_page_exact_ids_and_metadata_only(self):
        ids=[self.ids[0],self.ids[60],self.ids[-1]]
        reply=set_ratings(self.lib,dict(items=[dict(id=i,revision=0) for i in ids],rating=4))
        self.assertEqual({a['id'] for a in reply['assets']},set(ids))
        self.assertEqual(self.lib.rows('SELECT count(*) AS n FROM asset_notes')[0]['n'],3)
        self.assertEqual(self.lib.rows('SELECT * FROM assets'),self.before)
        self.assertEqual(set_ratings(self.lib,dict(items=[dict(id=i,revision=0) for i in ids],rating=4)),reply)
    def test_batch_conflict_missing_and_failure_are_all_or_nothing(self):
        ids=self.ids[:3];set_rating(self.lib,dict(id=ids[2],rating=2,revision=0))
        for tail in [ids[2],'f'*32]:
            with self.assertRaises(ValueError):set_ratings(self.lib,dict(items=[dict(id=i,revision=0) for i in [*ids[:2],tail]],rating=5))
            self.assertEqual(asset_info(self.lib,{'id':ids[0]})['rating'],0)
        self.lib.execute("CREATE TRIGGER qa_fail BEFORE INSERT ON asset_notes WHEN NEW.asset_id='"+ids[1]+"' BEGIN SELECT RAISE(ABORT,'QA storage failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):set_ratings(self.lib,dict(items=[dict(id=i,revision=0) for i in ids[:2]],rating=5))
        self.assertEqual(asset_info(self.lib,{'id':ids[0]})['rating'],0)
    def test_batch_rejects_duplicates_paths_and_limits(self):
        item=dict(id=self.ids[0],revision=0)
        for items in [[],[item,item],[item]*501,[dict(id=self.ids[0],revision=True)],[dict(id='/tmp/photo',revision=0)]]:
            with self.assertRaises(ValueError):set_ratings(self.lib,dict(items=items,rating=3))
    def test_named_edits_are_independent_and_legacy_preserved(self):
        legacy=draft(self.ids[6:8]);save_draft(self.lib,dict(revision=0,draft=legacy));a=self.create();b=self.create(2)
        content=draft(list(reversed(self.ids[:5])));content['options']['feather']=17
        saved=drafts.save(self.lib,dict(id=a['id'],revision=a['revision'],draft=content));self.assertTrue(saved['saved'])
        self.assertEqual(drafts.get(self.lib,{'id':a['id']})['draft'],content)
        self.assertEqual(drafts.get(self.lib,{'id':b['id']})['draft'],draft(self.ids[:5]))
        self.assertEqual(get_draft(self.lib)['draft'],legacy)
        self.assertEqual(self.lib.rows('SELECT * FROM assets'),self.before)
    def test_create_retry_is_idempotent_but_does_not_reuse_deleted_id(self):
        a=self.create();self.assertEqual(self.create(),a)
        drafts.manage(self.lib,'trash',dict(id=a['id'],revision=1))
        with self.assertRaises(ValueError):self.create()
    def test_rename_trash_restore_revision_and_stale_tab_cannot_resurrect(self):
        a=self.create();d=draft(self.ids[:5]);renamed=drafts.manage(self.lib,'rename',dict(id=a['id'],revision=1,name='推车 & <第二版>'))
        self.assertEqual(renamed['revision'],2)
        self.assertTrue(drafts.save(self.lib,dict(id=a['id'],revision=1,draft=d))['conflict'])
        gone=drafts.manage(self.lib,'trash',dict(id=a['id'],revision=2));self.assertEqual(gone['deleted'],1)
        with self.assertRaises(ValueError):drafts.save(self.lib,dict(id=a['id'],revision=2,draft=d))
        with self.assertRaises(ValueError):drafts.get(self.lib,{'id':a['id']})
        restored=drafts.manage(self.lib,'restore',dict(id=a['id'],revision=gone['revision']));self.assertEqual(restored['revision'],4)
        self.assertEqual(drafts.get(self.lib,{'id':a['id']})['draft'],d)
        self.assertTrue(drafts.save(self.lib,dict(id=a['id'],revision=2,draft=d))['conflict'])
    def test_missing_source_blocks_restore_without_deleting_draft(self):
        a=self.create();self.lib.execute('DELETE FROM assets WHERE id=?',(self.ids[0],))
        self.assertTrue(drafts.get(self.lib,{'id':a['id']})['issues'])
        self.assertEqual(len(drafts.listing(self.lib,{})['drafts']),1)
    def test_name_validation_and_no_path_fields(self):
        for name in ['', ' ', 'x'*81, 'bad\nname']:
            with self.assertRaises(ValueError):drafts.create(self.lib,dict(id='e'*32,name=name,draft=draft([])))
        with self.assertRaises(ValueError):drafts.create(self.lib,dict(id='e'*32,name='ok',draft=draft([]),path='/tmp/x'))
    def test_persistence_reopen_keeps_tombstones_and_brush_payload(self):
        from core import Library
        a=self.create();b=self.create(2);drafts.manage(self.lib,'trash',dict(id=b['id'],revision=1))
        self.lib.close();self.lib=Library(self.root/'library')
        self.assertEqual(drafts.get(self.lib,{'id':a['id']})['draft'],draft(self.ids[:5]))
        self.assertEqual(sum(x['deleted'] for x in drafts.listing(self.lib,{})['drafts']),1)
    def test_http_routes_auth_origin_and_legacy_coexist(self):
        from app import make_server
        from receiver import Receiver
        server=make_server(self.lib,Receiver(self.lib),0);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();url='http://127.0.0.1:'+str(server.server_port)
        try:
            token=re.search(r'name="photodock-token" content="([^"]+)"',urlopen(url).read().decode()).group(1)
            def post(route,data,**extra):
                return urlopen(Request(url+route,data=json.dumps(data).encode(),headers={'Content-Type':'application/json','X-PhotoDock-Token':token,**extra}))
            create=dict(id='d'*32,name='HTTP草稿',draft=draft(self.ids[:2]))
            with post('/api/drafts/create',create) as r:self.assertTrue(json.load(r)['saved'])
            with post('/api/drafts/get',{'id':'d'*32}) as r:self.assertEqual(json.load(r)['draft'],create['draft'])
            with post('/api/review/ratings',{'items':[{'id':self.ids[0],'revision':0}],'rating':4}) as r:self.assertEqual(json.load(r)['assets'][0]['rating'],4)
            for route,data in [('/api/drafts/list',{}),('/api/drafts/create',create),('/api/drafts/get',{'id':'d'*32}),('/api/drafts/save',dict(id='d'*32,revision=1,draft=create['draft'])),('/api/drafts/trash',dict(id='d'*32,revision=1)),('/api/drafts/restore',dict(id='d'*32,revision=1)),('/api/drafts/rename',dict(id='d'*32,revision=1,name='n')),('/api/review/ratings',{'items':[],'rating':0})]:
                for headers in [{'X-PhotoDock-Token':'bad'},{'Origin':'https://bad.example'}]:
                    with self.assertRaises(HTTPError) as e:post(route,data,**headers)
                    self.assertEqual(e.exception.code,403)
        finally:server.shutdown();server.server_close();thread.join()
    def test_ui_save_barriers_and_batch_identity(self):
        r=subprocess.run(['node',str(Path(__file__).with_name('multi_workspace.cjs'))],capture_output=True,text=True,timeout=20)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
    def test_ui_save_as_serializes_draft_identity_and_recovers_from_failure(self):
        r=subprocess.run(['node',str(Path(__file__).with_name('draft_transition.cjs'))],capture_output=True,text=True,timeout=20)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
    def test_ui_reopen_recovers_committed_creation_without_ack(self):
        r=subprocess.run(['node',str(Path(__file__).with_name('draft_close_recovery.cjs'))],capture_output=True,text=True,timeout=20)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
    def test_ui_save_as_identity_with_real_http_and_persisted_drafts(self):
        from app import make_server
        from receiver import Receiver
        server=make_server(self.lib,Receiver(self.lib),0);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();url='http://127.0.0.1:'+str(server.server_port)
        try:
            token=re.search(r'name="photodock-token" content="([^"]+)"',urlopen(url).read().decode()).group(1)
            r=subprocess.run(['node',str(Path(__file__).with_name('draft_transition.cjs')),'--http'],input=json.dumps(dict(url=url,token=token,draft=draft(self.ids[:5]))),capture_output=True,text=True,timeout=20)
            self.assertEqual(r.returncode,0,r.stdout+r.stderr)
            result=json.loads(r.stdout);self.assertTrue(result['only_expected_new_save'])
            self.assertEqual(self.lib.rows('SELECT count(*) AS n FROM studio_drafts')[0]['n'],2)
            self.assertEqual(drafts.get(self.lib,{'id':result['old_id']})['draft']['options']['feather'],10)
            self.assertEqual(drafts.get(self.lib,{'id':result['new_id']})['draft']['options']['feather'],19)
            self.assertEqual(self.lib.rows('SELECT * FROM assets'),self.before)
        finally:server.shutdown();server.server_close();thread.join()
