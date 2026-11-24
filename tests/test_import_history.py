"""Import-history regressions using generated ledgers and local gated threads.

No camera, mounted card, private media or NAS is accessed. History is a live
database snapshot; it does not claim a fixed catalogue or new integrity proof.
"""
import json
import sqlite3
import sys
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import digest
from tests import test_import_ledger as fixtures


class ImportHistoryTests(unittest.TestCase):
    setUp=fixtures.ImportLedgerTests.setUp
    tearDown=fixtures.ImportLedgerTests.tearDown
    task=fixtures.ImportLedgerTests.task
    item=fixtures.ImportLedgerTests.item
    receipt=fixtures.ImportLedgerTests.receipt

    def add_task(self,status='done',created='2020-07-08T12:00:00',backend='card'):
        tid=uuid.uuid4().hex
        self.task(tid,backend=backend)
        self.lib.execute('UPDATE import_tasks SET status=?,created=? WHERE id=?',(status,created,tid))
        return tid

    def history(self,**changes):
        body={'page':0,'page_size':20,'filter':'all'}
        body.update(changes)
        if type(body['page']) is int and body['page']>0 and 'revision' not in body:
            first=self.service.task_history(dict(body,page=0))
            body['revision']=first['revision']
        return self.service.task_history(body)

    def visible(self):
        return {task['id']:task for task in self.service.state()['tasks']}

    def test_all_history_pages_are_bounded_and_same_created_uses_rowid_order(self):
        for _ in range(44):self.add_task()
        expected=[row['id'] for row in self.lib.rows('SELECT id FROM import_tasks ORDER BY created DESC,rowid DESC')]
        pages=[self.history(page=p) for p in range(3)]
        self.assertEqual([len(page['tasks']) for page in pages],[20,20,5])
        self.assertTrue(all(page['total']==45 and page['total_pages']==3 for page in pages))
        self.assertEqual([task['id'] for page in pages for task in page['tasks']],expected)
        self.assertTrue(all(not page['page_reset'] and page['page_requested']==page['page'] for page in pages))
        self.assertEqual(len(set(expected)),45)

    def test_history_filters_use_task_terminal_state_without_inventing_success(self):
        expected={'unfinished':{self.tid},'completed':set(),'cancelled':set()}
        for status in ('done','cancelled','paused','running','waiting','queued','error',None):
            tid=self.add_task(status)
            target='completed' if status=='done' else 'cancelled' if status=='cancelled' else 'unfinished'
            expected[target].add(tid)
        for filter_name,ids in expected.items():
            result=self.history(filter=filter_name)
            self.assertEqual({task['id'] for task in result['tasks']},ids)
            self.assertEqual(result['total'],len(ids))
        self.assertEqual(self.history()['total'],9)

    def test_bad_inputs_are_rejected_and_valid_out_of_range_page_resets(self):
        for changes in ({'page':True},{'page':-1},{'page':1.0},{'page':'0'},
                        {'page_size':True},{'page_size':0},{'page_size':21},
                        {'filter':None},{'filter':[]},{'filter':'error'}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):self.history(**changes)
        with self.assertRaises(ValueError):self.service.task_history([])
        result=self.history(page=10**100)
        self.assertEqual((result['page'],result['page_requested'],result['page_reset']),(0,10**100,True))
        empty=self.history(filter='completed')
        self.assertEqual((empty['total'],empty['total_pages'],empty['page'],empty['page_reset']),(0,1,0,False))
        self.assertEqual(empty['tasks'],[])

    def test_filter_shrink_after_cancel_returns_same_snapshot_first_page(self):
        for _ in range(20):self.add_task('paused')
        last=self.history(filter='unfinished',page=1)
        self.assertEqual((last['total'],len(last['tasks'])),(21,1))
        self.assertEqual(last['tasks'][0]['id'],self.tid)
        self.service.control({'id':self.tid,'action':'cancel'})
        result=self.history(filter='unfinished',page=1,revision=last['revision'])
        self.assertEqual(result['reset_reason'],'catalog_changed')
        self.assertEqual((result['total'],result['total_pages'],result['page'],result['page_requested'],result['page_reset']),(20,1,0,1,True))
        self.assertEqual(len(result['tasks']),20)
        self.assertNotIn(self.tid,{task['id'] for task in result['tasks']})
        self.assertEqual(self.history(filter='cancelled')['tasks'][0]['id'],self.tid)

    def test_old_paused_task_is_recoverable_and_real_resumed_worker_remains_visible(self):
        for _ in range(20):self.add_task()
        self.assertNotIn(self.tid,self.visible())
        old=self.history(page=1)['tasks'][0]
        self.assertEqual(old['id'],self.tid)
        self.assertTrue(old['can_resume'])
        entered,release=threading.Event(),threading.Event()
        def held_run(tid,cancel):
            entered.set()
            if not release.wait(5):raise AssertionError('generated worker was not released')
        try:
            with patch.object(self.service,'_run',held_run):
                self.service.control({'id':self.tid,'action':'resume'})
            self.assertTrue(entered.wait(3))
            state=self.service.state()
            self.assertEqual(state['tasks'][0]['id'],self.tid)
            self.assertEqual(len(state['tasks']),20)
            self.assertEqual(state['activity']['tasks'],1)
            self.assertTrue(state['tasks'][0]['worker_active'])
            self.service.control({'id':self.tid,'action':'pause'})
            pinned=self.visible()[self.tid]
            self.assertEqual(pinned['status'],'paused')
            self.assertTrue(pinned['worker_active'])
            self.assertFalse(pinned['can_resume'])
            self.assertEqual(self.service.state()['activity']['tasks'],1)
        finally:
            release.set()
            thread=self.service.threads.get(self.tid)
            if thread:thread.join(3)
        self.assertEqual(self.service.state()['activity']['tasks'],0)
        self.assertNotIn(self.tid,self.visible())
        self.assertTrue(self.history(page=1)['tasks'][0]['can_resume'])

    def test_cancelled_worker_is_pinned_until_true_exit_even_without_thread_cache(self):
        for _ in range(20):self.add_task()
        entered,release=threading.Event(),threading.Event()
        def held():
            entered.set();release.wait(5)
        thread=self.lib.start_task(held,(),'import:'+self.tid)
        try:
            self.assertTrue(entered.wait(3))
            self.service.control({'id':self.tid,'action':'cancel'})
            task=self.visible()[self.tid]
            self.assertEqual(task['status'],'cancelled')
            self.assertTrue(task['worker_active'])
            self.assertFalse(task['can_resume'])
            self.assertEqual(self.service.state()['activity']['tasks'],1)
            self.assertTrue(self.history(filter='cancelled')['tasks'][0]['worker_active'])
        finally:
            release.set();thread.join(3)
        self.assertFalse(self.history(filter='cancelled')['tasks'][0]['worker_active'])

    def test_unregistered_thread_or_progress_observer_is_not_task_priority(self):
        for _ in range(20):self.add_task()
        release=threading.Event()
        unregistered=threading.Thread(target=lambda:release.wait(5),daemon=True)
        unregistered.start();self.service.threads[self.tid]=unregistered
        observer=self.lib.start_task(lambda:release.wait(5),(),'import-progress:'+self.tid+':generated')
        try:
            self.assertNotIn(self.tid,self.visible())
            self.assertEqual(self.service.state()['activity']['tasks'],1)
        finally:
            release.set();unregistered.join(3);observer.join(3)

    def test_legacy_metadata_and_auth_are_projected_without_python_manifest_decode(self):
        tid=self.add_task('paused',backend='sony')
        self.service.auth[tid]={'password':'GENERATED_PRIVATE_PASSWORD'}
        manifest={'identity':{'password':'PRIVATE_IDENTITY'},'selection':{
            'mode':'fixed','excluded_count':17,'keys':['generated-key-%08d'%i for i in range(10000)]}}
        self.lib.execute('UPDATE import_tasks SET manifest=? WHERE id=?',(json.dumps(manifest),tid))
        self.item('private-entry',tid=tid,locator={'password':'PRIVATE_LOCATOR'})
        with patch('import_service.json.loads',fixtures.no_card),patch('import_service.digest',fixtures.no_card),\
             patch('import_service.proof_current',fixtures.no_card),patch.object(self.service,'_reconcile',fixtures.no_card):
            result=self.history()
        task=next(task for task in result['tasks'] if task['id']==tid)
        self.assertEqual((task['selection_mode'],task['excluded_count']),('fixed',17))
        self.assertFalse(task['needs_auth'])
        serialized=json.dumps(result)
        for private in ('GENERATED_PRIVATE_PASSWORD','PRIVATE_IDENTITY','PRIVATE_LOCATOR','generated-key-','manifest','locator'):
            self.assertNotIn(private,serialized)
        self.service.auth.clear()
        self.assertTrue(next(task for task in self.history()['tasks'] if task['id']==tid)['needs_auth'])
        self.assertFalse(next(task for task in self.history()['tasks'] if task['id']==tid)['can_resume'])

    def test_history_error_counts_keep_receipt_failure_and_eof_unfinished(self):
        self.item('done','done',size=77)
        self.item('failed','error')
        self.item('archive-failed','archiving',receipt=self.receipt('error','generated receipt failure'))
        self.item('received-only','archiving',receipt=self.receipt('done'))
        task=self.history(filter='unfinished')['tasks'][0]
        self.assertEqual((task['total'],task['done'],task['duplicates'],task['failed'],task['error_count'],task['bytes_done']),(4,1,0,1,2,77))
        self.assertEqual(task['status'],'paused')

    def test_wal_writer_between_count_and_rows_preserves_view_and_next_query_resets(self):
        for _ in range(20):self.add_task('paused')
        external=sqlite3.connect(self.lib.root/'library.sqlite3')
        original=self.lib.rows
        revision=self.history(filter='unfinished')['revision']
        changed=[]
        def rows(sql,params=()):
            result=original(sql,params)
            if sql.startswith('SELECT COUNT(*) AS n FROM import_tasks') and not changed:
                external.execute("UPDATE import_tasks SET status='cancelled' WHERE id=?",(self.tid,))
                external.commit();changed.append(True)
            return result
        try:
            with patch.object(self.lib,'rows',rows):result=self.history(filter='unfinished',page=1,revision=revision)
            self.assertEqual((result['total'],result['page'],result['page_reset']),(21,1,False))
            self.assertEqual(result['tasks'][0]['id'],self.tid)
            self.assertEqual(result['tasks'][0]['status'],'paused')
            next_view=self.history(filter='unfinished',page=1)
            self.assertEqual((next_view['total'],next_view['page'],next_view['page_reset']),(20,0,True))
        finally:external.close()

    def test_readonly_history_does_not_commit_outer_transaction_or_modify_files_rows(self):
        sentinel=self.root/'generated-readonly.bin';sentinel.write_bytes(b'GENERATED HISTORY REFERENCE')
        before_files={path:(digest(path),path.stat().st_mtime_ns) for path in (sentinel,self.lib.config_path)}
        tables=('import_tasks','import_items','assets','receipts','jobs','events')
        before_rows={table:self.lib.rows('SELECT * FROM '+table) for table in tables}
        with self.lib.lock:
            self.lib.db.execute('BEGIN')
            self.lib.db.execute("UPDATE import_tasks SET status='cancelled' WHERE id=?",(self.tid,))
            self.assertEqual(self.history(filter='cancelled')['total'],1)
            self.assertTrue(self.lib.db.in_transaction)
            self.lib.db.rollback()
            denied={sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,
                    sqlite3.SQLITE_CREATE_INDEX,sqlite3.SQLITE_CREATE_TABLE}
            self.lib.db.set_authorizer(lambda action,*args:sqlite3.SQLITE_DENY if action in denied else sqlite3.SQLITE_OK)
            try:
                with patch('import_service.digest',fixtures.no_card),patch('import_service.proof_current',fixtures.no_card),\
                     patch.object(self.service,'_reconcile',fixtures.no_card):
                    for filter_name in ('all','unfinished','completed','cancelled'):self.history(filter=filter_name)
                    self.service.state()
            finally:self.lib.db.set_authorizer(lambda *args:sqlite3.SQLITE_OK)
        self.assertEqual(before_rows,{table:self.lib.rows('SELECT * FROM '+table) for table in tables})
        self.assertEqual(before_files,{path:(digest(path),path.stat().st_mtime_ns) for path in before_files})


if __name__=='__main__':unittest.main()
