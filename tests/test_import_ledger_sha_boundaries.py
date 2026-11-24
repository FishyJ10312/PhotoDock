"""Only generated ledger metadata; no files, workers or hardware verification."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Library,digest
from import_service import ImportService
import import_service


class NoSony:
    def available(self):return {'available':False,'fixture':True}


def forbidden(*args,**kwargs):raise AssertionError('A ledger view must not checksum or start a worker')


class ImportLedgerSHABoundaries(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='photodock-ledger-sha-boundary-')
        self.lib=Library(Path(self.temp.name).resolve()/'isolated-app')
        self.service=ImportService(self.lib,sony=NoSony(),card_runner=forbidden)
        self.tid='12'*16
        self.settings_sha=digest(self.lib.config_path)
        self.lib.execute('INSERT INTO import_tasks VALUES(?,?,?,?,?,?,?,?,?,?)',
            (self.tid,'card','GENERATED_NONEXISTENT_SOURCE',json.dumps({'scope':'all','day':'2026-10-14','media':'all'}),
             self.lib.config['library'],'{"selection":{"mode":"fixed","keys":[],"review_total":20,"excluded_count":0}}',
             'paused',0,'2026-10-14T00:00:00',''))

    def tearDown(self):
        self.assertEqual(digest(self.lib.config_path),self.settings_sha)
        self.assertFalse(self.lib.task_threads)
        self.service.close();self.assertTrue(self.lib.close(timeout=5)['closed']);self.temp.cleanup()

    def record(self,index,sha,status='done',bytes_value=12):
        entry={'source_key':f'generated-key-{index}','name':'GENERATED.JPG','kind':'image','bytes':bytes_value,
               'captured':'','slot':1+index%2,'locator':{'private':'generated-internal-marker'}}
        self.lib.execute('INSERT INTO import_items(task_id,source_key,entry,status,sha,error) VALUES(?,?,?,?,?,?)',
            (self.tid,entry['source_key'],json.dumps(entry),status,sha,'generated checksum error' if status=='error' else ''))
        if sha is not None and not self.lib.rows('SELECT id FROM assets WHERE sha=?',(sha,)):
            self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,source,kind,backup) VALUES(?,?,?,?,?,?,?,?,?)',
                (f'{index:032x}',sha,'GENERATED_ARCHIVE.JPG',str(Path(self.lib.config['library'])/f'NON_EXISTENT_{index}.JPG'),
                 12,'2026-10-14T00:00:00','generated ledger','image','disabled'))
        return entry['source_key']

    def view(self):
        with patch.object(import_service,'digest',side_effect=forbidden),patch.object(self.service,'_asset_intact',side_effect=forbidden),patch.object(self.service,'_card_process',side_effect=forbidden):
            result=self.service.task_entries({'id':self.tid,'page':0,'page_size':100,'filter':'all'})
        return {entry['source_key']:entry for entry in result['entries']}

    def test_embedded_nul_and_other_noncanonical_sha_cannot_claim_archive_location(self):
        valid='a'*64
        good=self.record(0,valid)
        duplicate=self.record(1,valid,'duplicate')
        invalid=[valid+'\x00junk',valid+'\x00','a'*63+'\x00','A'*64,'g'*64,'a'*63,'a'*65,'é'*64,
                 b'a'*64,'',None]
        bad=[self.record(index+2,value) for index,value in enumerate(invalid)]
        before=self.lib.db.total_changes
        rows=self.view()
        for source_key in (good,duplicate):
            self.assertIsNotNone(rows[source_key]['archive_id'])
            self.assertEqual(rows[source_key]['archive_name'],'GENERATED_ARCHIVE.JPG')
            self.assertTrue(rows[source_key]['archive_path'].startswith(self.lib.config['library']))
        for source_key in bad:
            with self.subTest(source_key=source_key):
                self.assertEqual(rows[source_key]['status'],'done','Raw ledger state must remain unchanged')
                for field in ('archive_id','archive_name','archive_path'):self.assertIsNone(rows[source_key][field])
        self.assertEqual(self.lib.db.total_changes,before)

    def test_pending_failed_and_excluded_rows_do_not_borrow_completed_asset_by_sha(self):
        valid='b'*64
        good=self.record(0,valid)
        hidden=[self.record(index+1,valid,status) for index,status in enumerate(('queued','archiving','error','excluded'))]
        rows=self.view()
        self.assertIsNotNone(rows[good]['archive_id'])
        for source_key in hidden:
            for field in ('archive_id','archive_name','archive_path'):self.assertIsNone(rows[source_key][field])
        self.assertEqual(rows[hidden[2]]['error'],'generated checksum error')

    def test_completed_byte_size_mismatch_does_not_claim_matching_sha_archive(self):
        valid='c'*64
        good=self.record(0,valid)
        mismatch=self.record(1,valid,'done',bytes_value=13)
        rows=self.view()
        self.assertIsNotNone(rows[good]['archive_id'])
        for field in ('archive_id','archive_name','archive_path'):self.assertIsNone(rows[mismatch][field])


if __name__=='__main__':unittest.main()
