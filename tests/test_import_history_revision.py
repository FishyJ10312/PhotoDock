"""Generated ledgers only: reliable page reset on concurrent catalogue change."""
import json
import sqlite3
import threading
import unittest
import uuid
from unittest.mock import patch
from tests import test_import_ledger as fixtures


class ImportHistoryRevisionTests(unittest.TestCase):
    setUp=fixtures.ImportLedgerTests.setUp
    tearDown=fixtures.ImportLedgerTests.tearDown
    task=fixtures.ImportLedgerTests.task

    def add(self,status='done'):
        tid=uuid.uuid4().hex;self.task(tid)
        self.lib.execute('UPDATE import_tasks SET status=?,created=? WHERE id=?',
                         (status,'2026-10-13T21:00:00',tid))
        return tid

    def seed45(self):
        self.lib.execute("UPDATE import_tasks SET status='done',created='2026-10-13T21:00:00'")
        for _ in range(44):self.add()

    def view(self,page=0,revision=None,filter='all'):
        body={'page':page,'page_size':20,'filter':filter}
        if revision is not None:body['revision']=revision
        return self.service.task_history(body)

    def collect(self,first,filter='all'):
        pages=[first]+[self.view(page,first['revision'],filter) for page in range(1,first['total_pages'])]
        self.assertTrue(all(not p['page_reset'] for p in pages[1:]))
        ids=[t['id'] for p in pages for t in p['tasks']]
        self.assertEqual(len(ids),len(set(ids)))
        self.assertEqual(len(ids),first['total'])
        return ids

    def test_45_equal_timestamps_then_insert46_explicit_reset_and_complete_traversal(self):
        self.seed45();first=self.view();new=self.add()
        second=self.view(1,first['revision'])
        self.assertEqual((second['page'],second['page_requested'],second['total']),(0,1,46))
        self.assertEqual(second['reset_reason'],'catalog_changed');self.assertTrue(second['page_reset'])
        self.assertNotEqual(second['revision'],first['revision']);self.assertEqual(second['tasks'][0]['id'],new)
        ids=self.collect(second)
        expected=[r['id'] for r in self.lib.rows('SELECT id FROM import_tasks ORDER BY created DESC,rowid DESC')]
        self.assertEqual(ids,expected)

    def test_delete_before_page_boundary_resets_without_skipping_remaining_rows(self):
        self.seed45();first=self.view();removed=first['tasks'][8]['id']
        self.lib.execute('DELETE FROM import_tasks WHERE id=?',(removed,))
        reset=self.view(1,first['revision']);self.assertEqual(reset['reset_reason'],'catalog_changed')
        ids=self.collect(reset);self.assertEqual(len(ids),44);self.assertNotIn(removed,ids)

    def test_delete_newest_then_insert_same_rowid_count_and_timestamp_still_resets(self):
        self.seed45();first=self.view();top=first['tasks'][0]['id']
        rowid=self.lib.rows('SELECT rowid FROM import_tasks WHERE id=?',(top,))[0]['rowid']
        self.lib.execute('DELETE FROM import_tasks WHERE id=?',(top,));new=self.add()
        self.assertEqual(self.lib.rows('SELECT rowid FROM import_tasks WHERE id=?',(new,))[0]['rowid'],rowid)
        reset=self.view(1,first['revision']);self.assertEqual(reset['total'],45)
        self.assertEqual(reset['reset_reason'],'catalog_changed');self.assertEqual(reset['tasks'][0]['id'],new)
        self.assertNotIn(top,self.collect(reset))

    def test_equal_count_filter_membership_swap_resets_but_in_group_pause_preserves_page(self):
        done=self.add();self.add();first=self.view(filter='completed')
        self.lib.execute("UPDATE import_tasks SET status='cancelled' WHERE id=?",(done,))
        self.lib.execute("UPDATE import_tasks SET status='done' WHERE id=?",(self.tid,))
        reset=self.view(0,first['revision'],'completed')
        self.assertEqual(reset['total'],first['total']);self.assertEqual(reset['reset_reason'],'catalog_changed')
        self.assertNotIn(done,{t['id'] for t in reset['tasks']});self.assertIn(self.tid,{t['id'] for t in reset['tasks']})
        for _ in range(23):self.add('paused')
        before=self.view(filter='unfinished')
        target=before['tasks'][0]['id']
        for status in ('queued','running','paused'):
            self.lib.execute('UPDATE import_tasks SET status=? WHERE id=?',(status,target))
        second=self.view(1,before['revision'],'unfinished')
        self.assertFalse(second['page_reset']);self.assertEqual(second['revision'],before['revision'])

    def test_nonfirst_page_needs_revision_and_bad_revisions_never_modify_rows(self):
        self.seed45();fresh=self.view(1)
        self.assertEqual((fresh['page'],fresh['reset_reason']),(0,'revision_required'))
        rows=self.lib.rows('SELECT * FROM import_tasks');revision=self.view()['revision']
        for bad in (True,1,1.5,[],{},'','+1','01',' 1','-1','9223372036854775808'):
            with self.subTest(value=bad),self.assertRaises(ValueError):self.view(1,bad)
        self.assertEqual(self.lib.rows('SELECT * FROM import_tasks'),rows)
        self.assertEqual(self.view()['revision'],revision)

    def test_wal_insert_between_revision_and_page_stays_in_one_snapshot(self):
        self.seed45();first=self.view();new=uuid.uuid4().hex
        external=sqlite3.connect(self.lib.root/'library.sqlite3');original=self.lib.rows;changed=[]
        def read(sql,params=()):
            rows=original(sql,params)
            if ' AS revision FROM import_history_revision' in sql and not changed:
                external.execute('INSERT INTO import_tasks VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (new,'card','GENERATED','{}','GENERATED','{}','done',0,'2026-10-13T21:00:00',''))
                external.commit();changed.append(True)
            return rows
        try:
            with patch.object(self.lib,'rows',read):page=self.view(1,first['revision'])
            self.assertFalse(page['page_reset']);self.assertEqual(page['total'],45)
            self.assertFalse(any(t['id']==new for t in page['tasks']))
            reset=self.view(2,first['revision']);self.assertEqual(reset['total'],46)
            self.assertEqual(reset['reset_reason'],'catalog_changed');self.assertEqual(reset['tasks'][0]['id'],new)
        finally:external.close()

    def test_revision_trigger_rollback_and_history_are_readonly(self):
        first=self.view();before=self.lib.rows('SELECT * FROM import_history_revision')
        with self.lib.lock:
            self.lib.db.execute('BEGIN')
            self.lib.db.execute("DELETE FROM import_tasks WHERE id=?",(self.tid,))
            self.assertNotEqual(self.view()['revision'],first['revision'])
            self.lib.db.rollback()
            self.assertEqual(self.lib.rows('SELECT * FROM import_history_revision'),before)
            denied={sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_CREATE_TRIGGER}
            self.lib.db.set_authorizer(lambda op,*args:sqlite3.SQLITE_DENY if op in denied else sqlite3.SQLITE_OK)
            try:self.assertEqual(self.view()['revision'],first['revision'])
            finally:self.lib.db.set_authorizer(None)

    def test_new_history_reset_never_hides_real_running_old_task(self):
        for _ in range(24):self.add()
        first=self.view();gate=threading.Event();entered=threading.Event()
        def hold():entered.set();gate.wait(5)
        worker=self.lib.start_task(hold,(),'import:'+self.tid)
        try:
            self.assertTrue(entered.wait(2));self.add()
            reset=self.view(1,first['revision']);self.assertTrue(reset['page_reset'])
            state=self.service.state();self.assertEqual(state['tasks'][0]['id'],self.tid)
            self.assertTrue(state['tasks'][0]['worker_active']);self.assertEqual(state['activity']['tasks'],1)
        finally:gate.set();worker.join(3)


if __name__=='__main__':unittest.main()
