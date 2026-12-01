"""Generated-only recovery tests. Faults are injected at the real HTTP reply seam."""
import json
from pathlib import Path
import re
import subprocess
import socket
import threading
import unittest
from unittest.mock import patch
from tests import test_review_workspace as fixtures
from tests.loopback_http import urlopen
from review_workspace import set_ratings,save_draft

class BatchRecoveryTests(unittest.TestCase):
    setUp=fixtures.WorkspaceTests.setUp
    tearDown=fixtures.WorkspaceTests.tearDown
    def run_scenario(self,mode,external=False):
        import app
        from receiver import Receiver
        ids=[self.ids[60],self.ids[0]]
        save_draft(self.lib,dict(revision=0,draft=fixtures.draft(list(reversed(ids)))))
        draft_before=self.lib.rows('SELECT * FROM studio_draft')
        attempts=[]
        def fault(lib,body):
            attempts.append(json.loads(json.dumps(body)))
            if len(attempts)==1 and mode=='before_failure':raise ValueError('QA: failed before commit')
            result=set_ratings(lib,body)
            if len(attempts)==1:
                if mode=='connection_drop':result['_qa_drop_ack']=True
                if mode=='mixed_revision':result['assets'][-1].pop('rating_revision')
                if mode=='reply_failure':raise ValueError('QA: acknowledgement unavailable after commit')
                if mode=='incomplete_assets':result['assets']=result['assets'][:-1]
                if mode=='missing_revision':
                    for a in result['assets']:a.pop('rating_revision')
                if mode=='stale_revision':
                    for a in result['assets']:a['rating_revision']=-1
            return result
        with patch.object(app,'set_ratings',fault):
            server=app.make_server(self.lib,Receiver(self.lib),0)
            self.assertNotIn(server.server_port,(8765,18765))
            original_send=server.RequestHandlerClass.send
            def send(handler,data,*args,**kwargs):
                if isinstance(data,dict) and data.get('_qa_drop_ack'):
                    handler.close_connection=True
                    handler.connection.shutdown(socket.SHUT_RDWR)
                    handler.connection.close()
                    return
                return original_send(handler,data,*args,**kwargs)
            server.RequestHandlerClass.send=send
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            try:
                url='http://127.0.0.1:'+str(server.server_port)
                token=re.search(r'name="photodock-token" content="([^"]+)"',urlopen(url).read().decode()).group(1)
                r=subprocess.run(['node',str(Path(__file__).with_name('batch_recovery.cjs'))],input=json.dumps(dict(url=url,token=token,ids=ids,mode=mode,external=external)),text=True,capture_output=True,timeout=15)
                print(r.stdout,end='')
                self.assertEqual(r.returncode,0,r.stdout+r.stderr)
            finally:server.shutdown();server.server_close();t.join()
        self.assertEqual(self.lib.rows('SELECT * FROM assets'),self.before)
        self.assertEqual(self.lib.rows('SELECT * FROM studio_draft'),draft_before)
        self.assertEqual(self.lib.rows('SELECT count(*) AS n FROM asset_notes')[0]['n'],2)
        self.assertEqual(attempts[0],attempts[1],'Retry must use the original requested ids/rating/revisions')
    def test_failure_before_commit_can_retry(self):self.run_scenario('before_failure')
    def test_committed_connection_drop_recovers(self):self.run_scenario('connection_drop')
    def test_mixed_versions_are_rejected_atomically(self):self.run_scenario('mixed_revision')
    def test_committed_reply_failure_recovers(self):self.run_scenario('reply_failure')
    def test_committed_incomplete_assets_recovers(self):self.run_scenario('incomplete_assets')
    def test_committed_missing_revision_must_not_report_success(self):self.run_scenario('missing_revision')
    def test_committed_invalid_revision_must_not_report_success(self):self.run_scenario('stale_revision')
    def test_external_change_blocks_uncertain_batch(self):self.run_scenario('reply_failure',True)
