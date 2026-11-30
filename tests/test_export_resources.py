"""Disk space and memory are checked before a composition starts; a full disk at save time is explained."""
import errno
import tempfile
import time
import unittest
from collections import namedtuple
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import ImageCms

import hidepth
from core import Library, digest
from imaging import Composer

SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
Usage = namedtuple('Usage', 'total used free')


class ExportResourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = Library(Path(self.tmp.name) / 'library')
        self.comp = Composer(self.lib)
        self.ids = []
        for i in range(3):
            path = Path(self.tmp.name) / ('f%d.tif' % i)
            with open(path, 'wb') as f:
                hidepth.write_tiff16(f, np.full((600, 1000, 3), 20000 + 50 * i, np.uint16), SRGB)
            self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,backup) VALUES(?,?,?,?,?,?,?,?,?,?)',
                             ('a%d' % i, digest(path), path.name, str(path), path.stat().st_size, '', '', 'generated', 'photo', 'disabled'))
            self.ids.append('a%d' % i)
        self.sources = {i: digest(Path(self.lib.asset(i)['path'])) for i in self.ids}

    def tearDown(self):
        self.assertEqual({i: digest(Path(self.lib.asset(i)['path'])) for i in self.ids}, self.sources)
        self.lib.close(timeout=8)
        self.tmp.cleanup()

    def jobs(self):
        return self.lib.rows('SELECT * FROM jobs')

    def wait(self, jid):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            row = self.lib.rows('SELECT * FROM jobs WHERE id=?', (jid,))[0]
            if row['status'] in ('done', 'error') and not self.comp.busy.locked():
                return row
            time.sleep(.02)
        self.fail('job did not finish')

    def exports(self):
        root = self.lib.root / 'exports'
        return sorted(p.name for p in root.iterdir()) if root.exists() else []

    def test_not_enough_disk_for_the_export_is_refused_before_any_work(self):
        before = self.exports()
        with patch('shutil.disk_usage', return_value=Usage(10**9, 10**9 - 100 * 1024**2, 100 * 1024**2)):
            with self.assertRaisesRegex(ValueError, '磁盘空间不足.*约需.*只剩'):
                self.comp.submit(dict(ids=self.ids, format='tiff16', align=False))
        self.assertEqual(self.jobs(), [])
        self.assertEqual(self.exports(), before)
        # With room to spare the same job runs.
        row = self.wait(self.comp.submit(dict(ids=self.ids, format='tiff16', align=False)))
        self.assertEqual(row['status'], 'done', row['error'])

    def test_full_size_beyond_this_computers_memory_is_refused_with_a_way_out(self):
        with patch('job_resources.physical_memory', return_value=64 * 1024**2):
            with self.assertRaisesRegex(ValueError, '内存.*JPEG'):
                self.comp.submit(dict(ids=self.ids, format='tiff16', align=False))
            self.assertEqual(self.jobs(), [])
            # The 4000 px paths have a bounded working set and are not affected.
            row = self.wait(self.comp.submit(dict(ids=self.ids, format='png', align=False)))
        self.assertEqual(row['status'], 'done', row['error'])

    def test_disk_filling_up_while_saving_is_explained_and_leaves_no_partial_files(self):
        def full(stream, *args, **kwargs):
            stream.write(b'\0' * 4096)
            raise OSError(errno.ENOSPC, 'No space left on device')
        with patch('hidepth.write_tiff16', side_effect=full):
            row = self.wait(self.comp.submit(dict(ids=self.ids, format='tiff16', align=False)))
        self.assertEqual(row['status'], 'error')
        self.assertIn('磁盘空间不足，成片没有保存', row['error'])
        self.assertNotIn('Errno', row['error'])
        self.assertEqual(self.exports(), [])


if __name__ == '__main__':
    unittest.main()
