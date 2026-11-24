import json
import tempfile
import unittest
from pathlib import Path
from core import Library
from receipt_history import day_groups, receipt_page


class ReceiptDaysTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.lib=Library(Path(self.temp.name)/'data')
    def tearDown(self):
        self.lib.close();self.temp.cleanup()
    def add(self, number, day='2026-11-13', status='done'):
        self.lib.execute('INSERT INTO receipts(id,name,stage,source,status,error,created,metadata) VALUES(?,?,?,?,?,?,?,?)',
                         (f'{number:032x}',f'IMAGE-{number}.ARW','private-stage','FTP',status,'reason' if status=='error' else '',day+'T23:59:59','{}'))
    def test_group_counts_cover_all_receipts_not_only_latest_thirty(self):
        for i in range(135):self.add(i,status=['done','duplicate','queued','error','processing'][i%5])
        groups=day_groups(self.lib);self.assertEqual(len(groups),1)
        self.assertEqual(groups[0],dict(day='2026-11-13',total=135,done=27,duplicates=27,pending=54,errors=27))
    def test_seven_dates_newest_first_and_receiving_date_does_not_shift_timezone(self):
        for i in range(10):self.add(i,'2026-11-'+str(i+1).zfill(2))
        groups=day_groups(self.lib);self.assertEqual([g['day'] for g in groups],[f'2026-11-{i:02}' for i in range(10,3,-1)])
        self.assertEqual(receipt_page(self.lib,{'day':'2026-11-10'})['rows'][0]['created'],'2026-11-10T23:59:59')
    def test_paging_freezes_scope_during_new_receipts_and_never_exposes_stage(self):
        for i in range(135):self.add(i)
        first=receipt_page(self.lib,{'day':'2026-11-13'});self.assertEqual(len(first['rows']),60)
        self.add(999)
        second=receipt_page(self.lib,{'day':'2026-11-13','upper':first['upper'],'before':first['next']})
        third=receipt_page(self.lib,{'day':'2026-11-13','upper':second['upper'],'before':second['next']})
        rows=first['rows']+second['rows']+third['rows'];self.assertEqual(len(rows),135);self.assertEqual(len({r['id'] for r in rows}),135)
        self.assertEqual(third['total'],135);self.assertIsNone(third['next']);self.assertNotIn('private-stage',json.dumps(rows))
        self.assertEqual(len(receipt_page(self.lib,{'day':'2026-11-14'})['rows']),0)
    def test_rejects_invalid_dates_cursors_and_injection(self):
        for request in ({'day':'2026-02-30'},{'day':"x' OR 1=1"},{'day':'2026-11-13','before':'1'},
                        {'day':'2026-11-13','upper':'2','before':'3'}, {'day':'2026-11-13','upper':'-1'}, {'day':'2026-11-13','extra':True}):
            with self.subTest(request=request),self.assertRaises(ValueError):receipt_page(self.lib,request)
    def test_summary_is_read_only(self):
        self.add(1);settings=self.lib.config_path.read_bytes();before=self.lib.rows('SELECT * FROM receipts')
        day_groups(self.lib);receipt_page(self.lib,{'day':'2026-11-13'})
        self.assertEqual(self.lib.rows('SELECT * FROM receipts'),before);self.assertEqual(self.lib.config_path.read_bytes(),settings)
