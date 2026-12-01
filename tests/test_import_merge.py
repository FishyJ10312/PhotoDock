"""Bounded cancellable ledger preparation; generated local data only."""
import json
import sqlite3
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import digest
from import_service import MERGE_BATCH_SIZE
from tests import test_import_ledger as ledger
from tests import test_import_selection as selection


class ImportMergeTests(unittest.TestCase):
    setUp=ledger.ImportLedgerTests.setUp
    tearDown=ledger.ImportLedgerTests.tearDown
    task=ledger.ImportLedgerTests.task
    item=ledger.ImportLedgerTests.item
    receipt=ledger.ImportLedgerTests.receipt

    def entries(self,count=300,prefix='generated'):
        return [{'source_key':'%s-%04d'%(prefix,i),'name':'PHOTO.JPG','kind':'photo',
                 'bytes':100,'captured':'2020-07-08T12:00:00','slot':1,'rating':3,
                 'protected':True,'locator':{'generated':i}} for i in range(count)]

    def task_row(self):
        return self.lib.rows('SELECT * FROM import_tasks WHERE id=?',(self.tid,))[0]

    def seed(self,entries,status='queued'):
        with self.lib.lock:
            self.lib.db.executemany('INSERT INTO import_items(task_id,source_key,entry,status) VALUES(?,?,?,?)',
                [(self.tid,e['source_key'],json.dumps(e,ensure_ascii=False),status) for e in entries])
            self.lib.db.commit()

    def rows(self):
        return self.lib.rows('SELECT * FROM import_items WHERE task_id=? ORDER BY rowid',(self.tid,))

    def refresh(self,entries,cancel=None,all_entries=None):
        task=self.task_row()
        identity=json.loads(task['manifest']).get('identity')
        return self.service._refresh_items(task,{'entries':entries,'all_entries':entries if all_entries is None else all_entries,'identity':identity},cancel)

    def trace(self):
        result=[]
        self.lib.db.set_trace_callback(result.append)
        return result

    def test_pre_cancel_or_stop_does_not_create_or_update_any_item(self):
        entries=self.entries(5);self.seed(entries)
        before=self.rows()
        cancel=threading.Event();cancel.set()
        for target in ('merge','refresh'):
            with self.subTest(target=target),self.assertRaises(InterruptedError):
                if target=='merge':self.service._merge_items(self.tid,self.entries(8),cancel)
                else:self.refresh(self.entries(8),cancel)
        self.service.stop.set()
        with self.assertRaises(InterruptedError):self.service._merge_items(self.tid,self.entries(8))
        with self.assertRaises(InterruptedError):self.refresh(self.entries(8))
        self.assertEqual(self.rows(),before)

    def test_unchanged_semantic_entries_have_zero_updates_and_bounded_lookup(self):
        entries=self.entries(300);self.seed(entries)
        entries=[dict(reversed(list(entry.items()))) for entry in entries]
        trace=self.trace()
        self.refresh(entries)
        self.assertFalse(any(sql.startswith('UPDATE import_items') or sql.startswith('INSERT INTO import_items') for sql in trace))
        lookups=[sql for sql in trace if sql.startswith('SELECT source_key,entry,status')]
        self.assertEqual(len(lookups),3)
        scope=[sql for sql in trace if sql.startswith('SELECT rowid AS row_id,source_key,status')]
        self.assertEqual(len(scope),3)
        self.assertEqual(sum(sql.startswith('RELEASE SAVEPOINT import_merge_') for sql in trace),6)
        progress=self.service._progress_state(self.tid)
        self.assertEqual(progress['phase'],'preparing')
        self.assertIsNone(progress['current_file'])
        self.assertEqual(progress['preparation'],{'stage':'scope','checked':300,'total':300,
            'measurement':'ledger_entries_checked','progress':1})

    def test_changed_entries_commit_small_batches_and_report_actual_checked(self):
        entries=self.entries(300);self.seed(entries)
        changed=[dict(entry,rating=4) for entry in entries]
        trace=self.trace();observations=[]
        observe=self.service._observe_preparation
        def report(*args,**kwargs):
            observe(*args,**kwargs)
            observations.append(self.service._progress_state(self.tid)['preparation'])
        with patch.object(self.service,'_observe_preparation',report):self.refresh(changed)
        self.assertEqual(sum(sql.startswith('UPDATE import_items SET entry=') for sql in trace),300)
        self.assertEqual(sum(sql.startswith('RELEASE SAVEPOINT import_merge_') for sql in trace),6)
        self.assertEqual([p['checked'] for p in observations if p and p['stage']=='entries'],[0,128,256,300])
        self.assertEqual([p['checked'] for p in observations if p and p['stage']=='scope'],[0,128,256,300])
        self.assertTrue(all(json.loads(row['entry'])['rating']==4 for row in self.rows()))

    def test_cancel_during_current_sql_batch_rolls_back_only_current_batch(self):
        entries=self.entries(300);self.seed(entries)
        cancel=threading.Event();updates=[]
        def trace(sql):
            if sql.startswith('UPDATE import_items SET entry='):
                updates.append(sql)
                if len(updates)==MERGE_BATCH_SIZE+3:cancel.set()
        self.lib.db.set_trace_callback(trace)
        with self.assertRaises(InterruptedError):self.refresh([dict(e,rating=5) for e in entries],cancel)
        self.lib.db.set_trace_callback(None)
        rows=self.rows()
        self.assertTrue(all(json.loads(row['entry'])['rating']==5 for row in rows[:128]))
        self.assertTrue(all(json.loads(row['entry'])['rating']==3 for row in rows[128:]))
        self.assertFalse(self.lib.db.in_transaction)

    def test_sql_failure_rolls_back_current_batch_and_preserves_outer_transaction(self):
        entries=self.entries(10)
        self.lib.db.execute("CREATE TRIGGER generated_merge_failure BEFORE INSERT ON import_items WHEN NEW.source_key='generated-0004' BEGIN SELECT RAISE(ABORT,'generated write failure'); END")
        with self.lib.lock:
            self.lib.db.execute('BEGIN')
            self.lib.db.execute("UPDATE import_tasks SET error='caller-owned' WHERE id=?",(self.tid,))
            with self.assertRaises(sqlite3.IntegrityError):self.service._merge_items(self.tid,entries)
            self.assertTrue(self.lib.db.in_transaction)
            self.assertEqual(self.rows(),[])
            self.assertEqual(self.task_row()['error'],'caller-owned')
            self.lib.db.rollback()
        self.assertEqual(self.task_row()['error'],'')

    def test_successful_batches_do_not_commit_caller_owned_transaction(self):
        with self.lib.lock:
            self.lib.db.execute('BEGIN')
            self.service._merge_items(self.tid,self.entries(260))
            self.assertEqual(len(self.rows()),260)
            self.assertTrue(self.lib.db.in_transaction)
            self.lib.db.rollback()
        self.assertEqual(self.rows(),[])

    def test_done_duplicate_and_archiving_entry_receipt_identity_are_unchanged(self):
        statuses=('done','duplicate','archiving')
        for status in statuses:
            self.item(status,status,receipt='generated-receipt-'+status,sha='a'*64)
        before=self.rows()
        refreshed=[dict(json.loads(row['entry']),rating=1,locator={'replacement':True}) for row in before]
        self.refresh(refreshed)
        self.assertEqual(self.rows(),before)
        self.refresh([])
        self.assertEqual(self.rows(),before)

    def test_scope_exclusions_and_restorations_are_batched_and_cancellable(self):
        entries=self.entries(300);self.seed(entries)
        self.refresh(entries[:128])
        self.assertEqual([r['status'] for r in self.rows()],[*(['queued']*128),*(['excluded']*172)])
        cancel=threading.Event();before=self.rows();updates=[]
        def trace(sql):
            if sql.startswith('UPDATE import_items SET status='):
                updates.append(sql)
                if len(updates)==3:cancel.set()
        self.lib.db.set_trace_callback(trace)
        with self.assertRaises(InterruptedError):self.refresh(entries,cancel)
        self.lib.db.set_trace_callback(None)
        self.assertEqual(self.rows(),before)
        self.refresh(entries)
        self.assertTrue(all(r['status']=='queued' for r in self.rows()))

    def test_fixed_selection_does_not_expand_and_missing_version_fails_before_merge(self):
        entries=self.entries(4);self.seed(entries[:2])
        fixed={'selection':{'mode':'fixed','keys':[e['source_key'] for e in entries[:2]],'excluded_count':2}}
        self.lib.execute('UPDATE import_tasks SET manifest=? WHERE id=?',(json.dumps(fixed),self.tid))
        self.refresh(entries)
        self.assertEqual({r['source_key'] for r in self.rows()},{e['source_key'] for e in entries[:2]})
        before=self.rows()
        with self.assertRaisesRegex(ValueError,'手选的来源文件已变化'):self.refresh(entries[1:])
        self.assertEqual(self.rows(),before)

    def _registered_control_boundary(self,action):
        entries=self.entries(300);self.seed(entries)
        cancel=threading.Event();self.service.cancels[self.tid]=cancel
        entered,release=threading.Event(),threading.Event();errors=[];calls=[]
        original=self.service._merge_chunk
        def gated(*args,**kwargs):
            calls.append(True)
            if len(calls)==2:
                entered.set()
                if not release.wait(5):raise AssertionError('generated batch gate timed out')
            return original(*args,**kwargs)
        def run():
            try:self.refresh([dict(e,rating=5) for e in entries],cancel)
            except InterruptedError:pass
            except Exception as error:errors.append(error)
            finally:
                with self.service.progress_lock:self.service.progress.pop(self.tid,None)
        with patch.object(self.service,'_merge_chunk',gated):
            thread=self.lib.start_task(run,(),'import:'+self.tid)
            self.service.threads[self.tid]=thread
            try:
                self.assertTrue(entered.wait(3))
                state=self.service.state()['tasks'][0]
                self.assertEqual(state['preparation']['checked'],128)
                self.assertEqual((state['done'],state['duplicates'],state['bytes_done']),(0,0,0))
                self.service.control({'id':self.tid,'action':action})
                snapshot=self.rows()
                self.assertIsNone(self.service.state()['tasks'][0]['preparation'])
                release.set();thread.join(3)
                self.assertFalse(thread.is_alive())
                self.assertEqual(self.rows(),snapshot)
                self.assertEqual(self.task_row()['status'],'paused' if action=='pause' else 'cancelled')
                self.assertEqual(errors,[])
            finally:release.set();thread.join(3)

    def test_registered_worker_pause_acknowledges_between_batches_without_new_commits(self):
        self._registered_control_boundary('pause')

    def test_registered_worker_cancel_acknowledges_between_batches_without_new_commits(self):
        self._registered_control_boundary('cancel')

    def test_preparation_token_rejects_old_stage_attempt_and_stopped_samples(self):
        token=self.service._phase(self.tid,'preparing')
        observe=self.service._observe_preparation
        observe(self.tid,token,'entries',1,2)
        observe(self.tid,token,'scope',0,2)
        observe(self.tid,token,'entries',2,2)
        self.assertEqual(self.service._progress_state(self.tid)['preparation']['stage'],'scope')
        new=self.service._phase(self.tid,'preparing')
        observe(self.tid,token,'scope',2,2)
        self.assertIsNone(self.service._progress_state(self.tid)['preparation'])
        observe(self.tid,new,'entries',0,0)
        self.assertEqual(self.service._progress_state(self.tid)['preparation']['progress'],0)
        self.service.control({'id':self.tid,'action':'cancel'})
        observe(self.tid,new,'entries',0,0)
        self.assertIsNone(self.service._progress_state(self.tid)['preparation'])
        self.service._phase(self.tid,'copying',self.entries(1)[0])
        self.assertIsNone(self.service._progress_state(self.tid)['preparation'])

    def test_real_resume_fresh_scans_before_copy_and_does_not_expand_fixed_selection(self):
        camera=selection.GeneratedSony();self.service.sony=camera
        body={'backend':'sony','source':'usb:generated','scope':'all','auth':{'password':'GENERATED_AUTH'}}
        sid=self.service.scan(body)['scan_id']
        selection.wait_for(lambda:self.service.scans[sid]['status']!='scanning')
        entered,release=threading.Event(),threading.Event()
        original=self.service._merge_chunk;gated=[]
        def gate(*args,**kwargs):
            if not gated:
                gated.append(True);entered.set();release.wait(5)
            return original(*args,**kwargs)
        with patch.object(self.service,'_merge_chunk',gate):
            tid=self.service.start({'scan_id':sid,'selection':selection.selection(3,[0])})['id']
            try:
                self.assertTrue(entered.wait(3))
                self.service.control({'id':tid,'action':'pause'})
                release.set();self.service.threads[tid].join(3)
            finally:release.set()
        self.assertEqual(camera.downloads,[])
        prior_scans=camera.calls
        camera.add('new-after-pause','NEW.JPG',selection.image_bytes('blue'))
        self.service.control({'id':tid,'action':'resume'})
        selection.wait_for(lambda:self.lib.rows('SELECT status FROM import_tasks WHERE id=?',(tid,))[0]['status']=='done')
        self.assertGreater(camera.calls,prior_scans)
        self.assertEqual([download[0] for download in camera.downloads],['photo'])
        self.assertEqual(len(self.lib.rows('SELECT * FROM import_items WHERE task_id=?',(tid,))),1)
        self.assertEqual(len(self.lib.rows('SELECT * FROM assets')),1)

    def test_already_committed_receipt_reconciles_even_after_preparation_cancel(self):
        path=self.lib.root/'inbox'/'generated-photo.JPG';path.write_bytes(selection.image_bytes())
        sha=digest(path)
        rid=self.lib.enqueue(path,'GENERATED.JPG','generated',metadata={'layout':'date_media'})
        selection.wait_for(lambda:self.lib.rows('SELECT status FROM receipts WHERE id=?',(rid,))[0]['status']=='done')
        self.item('receipt','archiving',size=len(selection.image_bytes()),receipt=rid,sha=sha)
        before=self.rows()[0]
        self.refresh([dict(json.loads(before['entry']),rating=0)])
        self.assertEqual(self.rows()[0],before)
        cancel=threading.Event();cancel.set()
        self.service._reconcile(self.tid,cancel)
        self.assertEqual(self.rows()[0]['status'],'done')
        self.assertEqual(self.rows()[0]['receipt_id'],rid)
        self.assertEqual(self.rows()[0]['sha'],sha)


if __name__=='__main__':unittest.main()
