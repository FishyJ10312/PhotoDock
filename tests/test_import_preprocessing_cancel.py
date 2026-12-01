"""Generated-only cancellation during pre-SQL and post-merge memory passes."""
import json
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from core import digest
from import_service import MERGE_BATCH_SIZE
from tests import test_import_ledger as ledger
from tests import test_import_merge as merge
from tests import test_import_selection as selection


class ImportPreprocessingCancelTests(unittest.TestCase):
    setUp=ledger.ImportLedgerTests.setUp
    tearDown=ledger.ImportLedgerTests.tearDown
    task=ledger.ImportLedgerTests.task
    item=ledger.ImportLedgerTests.item

    def archived(self):
        incoming=self.root/'generated-archive.JPG';incoming.write_bytes(selection.image_bytes())
        rid=self.lib.enqueue(incoming,'GENERATED.JPG','generated',metadata={'layout':'date_media'})
        selection.wait_for(lambda:self.lib.rows('SELECT status FROM receipts WHERE id=?',(rid,))[0]['status']=='done')
        asset=self.lib.rows('SELECT * FROM assets')[0]
        self.item('already-archived','done',size=asset['bytes'],receipt=rid,sha=asset['sha'])
        self.item('already-existing','duplicate',size=55,sha='b'*64)
        self.item('still-archiving','archiving',size=91,receipt='generated-pending',sha='c'*64)
        return {r['source_key']:r for r in self.lib.rows('SELECT * FROM import_items')},asset

    def boundary(self,stage,action):
        before,asset=self.archived();saved_path=Path(asset['path']);saved=(digest(saved_path),self.lib.rows('SELECT * FROM assets'),self.lib.rows('SELECT * FROM receipts'))
        entered,release=threading.Event(),threading.Event();seen=[0];active=[stage!='selected'];errors=[]
        size=MERGE_BATCH_SIZE*3+17
        entries=merge.ImportMergeTests.entries(self,size)
        def touch():
            if not active[0]:return
            seen[0]+=1
            if seen[0]==8:
                entered.set()
                if not release.wait(5):raise AssertionError('Generated preparation gate timed out')
        class ObservedList(list):
            def __iter__(self):
                for value in super().__iter__():touch();yield value
        class ObservedEntry(dict):
            def get(self,key,default=None):
                if stage=='existing' and key=='source_key':touch()
                return super().get(key,default)
            def __getitem__(self,key):
                if stage in ('filter','selected') and key=='source_key':touch()
                return super().__getitem__(key)
        keys=[e['source_key'] for e in entries]
        manifest={'identity':None,'selection':{'mode':'fixed','keys':keys,'excluded_count':2} if stage!='selected' else {'mode':'all'}}
        raw=json.dumps(manifest);self.lib.execute('UPDATE import_tasks SET manifest=?,status=\'queued\',watch=0 WHERE id=?',(raw,self.tid))
        all_entries=[ObservedEntry(e) for e in entries] if stage=='existing' else entries
        used=[ObservedEntry(e) for e in entries] if stage in ('filter','selected') else entries
        result={'identity':None,'entries':used,'all_entries':all_entries}
        original_loads=json.loads;original_merge=self.service._merge_items
        def loads(text,*args,**kwargs):
            value=original_loads(text,*args,**kwargs)
            if text==raw:
                if stage in ('decode','wanted'):value['selection']['keys']=ObservedList(value['selection']['keys'])
                if stage=='decode':
                    entered.set()
                    if not release.wait(5):raise AssertionError('Generated decoder-return gate timed out')
            return value
        def merged(*args,**kwargs):
            original_merge(*args,**kwargs)
            if stage=='selected':active[0]=True
        cancel=threading.Event();self.service.cancels[self.tid]=cancel
        with patch('import_service.json.loads',loads),patch.object(self.service,'_read_scan',return_value=result),patch.object(self.service,'_merge_items',merged),patch.object(self.service,'_cycle',side_effect=AssertionError('Cancelled preparation must never copy media')):
            def run():
                try:self.service._run(self.tid,cancel)
                except BaseException as error:errors.append(repr(error))
            worker=self.lib.start_task(run,(),'import:'+self.tid);self.service.threads[self.tid]=worker
            try:
                self.assertTrue(entered.wait(3),stage)
                state=self.service.state()['tasks'][0]
                self.assertEqual((state['done'],state['duplicates'],state['bytes_done']),(1,1,asset['bytes']+55))
                self.service.control({'id':self.tid,'action':action})
                at_ack=seen[0];ack_rows=self.lib.rows('SELECT * FROM import_items ORDER BY rowid')
                self.assertIsNone(self.service.state()['tasks'][0]['preparation'])
                release.set();worker.join(3);self.assertFalse(worker.is_alive());self.assertEqual(errors,[])
                self.assertEqual(seen[0],at_ack if stage=='decode' else MERGE_BATCH_SIZE)
                self.assertEqual(self.lib.rows('SELECT * FROM import_items ORDER BY rowid'),ack_rows)
                current={r['source_key']:r for r in ack_rows}
                for key,row in before.items():self.assertEqual(current[key],row)
                self.assertEqual(len(current),len(before)+(size if stage=='selected' else 0))
                final=self.service.state()['tasks'][0]
                self.assertEqual(final['status'],'cancelled' if action=='cancel' else 'paused')
                self.assertFalse(final['worker_active']);self.assertIsNone(final['phase'])
                self.assertEqual((final['done'],final['duplicates'],final['bytes_done']),(1,1,asset['bytes']+55))
                self.assertEqual((digest(saved_path),self.lib.rows('SELECT * FROM assets'),self.lib.rows('SELECT * FROM receipts')),saved)
                self.assertEqual(self.service.state()['activity']['tasks'],0)
            finally:release.set();worker.join(3)

    def boundaries(self,stage):
        for index,action in enumerate(('pause','cancel')):
            if index:self.tearDown();self.setUp()
            with self.subTest(action=action):self.boundary(stage,action)

    def test_pause_and_cancel_after_manifest_decode_stop_before_lookup_or_merge(self):self.boundaries('decode')
    def test_pause_and_cancel_while_collecting_fixed_selection_keys(self):self.boundaries('wanted')
    def test_pause_and_cancel_while_collecting_present_source_keys(self):self.boundaries('existing')
    def test_pause_and_cancel_while_filtering_source_entries(self):self.boundaries('filter')
    def test_pause_and_cancel_after_merge_before_scope_preserve_committed_rows(self):self.boundaries('selected')

    def test_global_shutdown_while_collecting_source_keys_stops_before_new_ledger_writes(self):
        before=self.lib.rows('SELECT * FROM import_items');reads=[];service=self.service
        class Source(dict):
            def get(self,key,default=None):
                if key=='source_key':
                    reads.append(True)
                    if len(reads)==8:service.stop.set()
                return super().get(key,default)
        self.lib.execute('UPDATE import_tasks SET manifest=? WHERE id=?',(json.dumps({'selection':{'mode':'fixed','keys':['chosen']}}),self.tid))
        task=self.lib.rows('SELECT * FROM import_tasks WHERE id=?',(self.tid,))[0]
        with self.assertRaises(InterruptedError):self.service._refresh_items(task,{'identity':None,'entries':[],'all_entries':[Source(source_key='chosen') for _ in range(1000)]})
        self.assertEqual(len(reads),MERGE_BATCH_SIZE);self.assertEqual(self.lib.rows('SELECT * FROM import_items'),before)

    def test_cancelled_empty_incoming_merge_does_not_proceed_to_scope(self):
        self.item('keep-queued','queued');before=self.lib.rows('SELECT * FROM import_items');cancel=threading.Event()
        task=self.lib.rows('SELECT * FROM import_tasks WHERE id=?',(self.tid,))[0]
        with patch.object(self.service,'_merge_items',side_effect=lambda *a,**k:cancel.set()),patch.object(self.service,'_scope_chunk',side_effect=AssertionError('No scope after cancel')):
            with self.assertRaises(InterruptedError):self.service._refresh_items(task,{'identity':json.loads(task['manifest'])['identity'],'entries':[],'all_entries':[]},cancel)
        self.assertEqual(self.lib.rows('SELECT * FROM import_items'),before)


if __name__=='__main__':unittest.main()
