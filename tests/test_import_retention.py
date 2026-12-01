"""Bounded generated preview manifests, without any physical source access."""
import json
import tempfile
import unittest
from pathlib import Path

from core import Library
from import_service import ImportService
from tests.test_import_service import FakeSony, wait_for


class ImportRetentionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.lib=Library(Path(self.temp.name)/'data')
        self.service=ImportService(self.lib,FakeSony())

    def tearDown(self):
        self.service.close();self.lib.close();self.temp.cleanup()

    def scan(self):
        sid=self.service.scan({'backend':'sony','source':'usb:fake','scope':'all',
                               'auth':{'password':'generated-memory-only'}})['scan_id']
        wait_for(lambda:self.service.scans[sid]['status']=='ready')
        wait_for(lambda:self.service.state()['activity']['scans']==0)
        return sid

    def test_ninth_scan_expires_old_manifest_credentials_and_paging(self):
        first=self.scan()
        for _ in range(8):self.scan()
        self.assertEqual(len(self.service.scans),8)
        self.assertNotIn(first,self.service.scans)
        self.assertNotIn(first,self.service.auth)
        self.assertNotIn(first,self.service.cancels)
        with self.assertRaisesRegex(ValueError,'扫描'):
            self.service.entries({'scan_id':first})
        with self.assertRaisesRegex(ValueError,'扫描'):
            self.service.start({'scan_id':first})
        self.assertNotIn('generated-memory-only',json.dumps(self.service.state()))

    def test_expiring_preview_does_not_drop_credentials_needed_by_durable_task(self):
        sid=self.scan()
        tid=self.service.start({'scan_id':sid})['id']
        wait_for(lambda:not self.service.threads[tid].is_alive())
        self.assertEqual(self.lib.rows('SELECT status FROM import_tasks WHERE id=?',(tid,))[0]['status'],'done')
        for _ in range(8):self.scan()
        self.assertNotIn(sid,self.service.scans)
        self.assertNotIn(sid,self.service.auth)
        self.assertIn(tid,self.service.auth)
        self.assertEqual(self.service.auth[tid]['password'],'generated-memory-only')
        self.service.control({'id':tid,'action':'pause'})
        task=next(t for t in self.service.state()['tasks'] if t['id']==tid)
        self.assertFalse(task['needs_auth']);self.assertTrue(task['can_resume'])


if __name__=='__main__':unittest.main()
