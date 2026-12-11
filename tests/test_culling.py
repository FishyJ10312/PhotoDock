"""Culling features: camera details, pick/reject flags, color labels, native previews."""
import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from PIL.TiffImagePlugin import IFDRational
import asset_catalog
import asset_flags
import db_backup
import native_preview
import review_workspace
from core import Library
from media_metadata import read_metadata


def camera_jpeg(path, color='green'):
    image = Image.new('RGB', (64, 48), color)
    exif = Image.Exif()
    exif[271] = 'SONY'
    exif[272] = 'ILCE-7M5'
    exif[306] = '2026:11:20 10:00:00'
    sub = exif.get_ifd(0x8769)
    sub[36867] = '2026:11:20 10:00:00'
    sub[33434] = IFDRational(1, 250)
    sub[33437] = IFDRational(28, 10)
    sub[34855] = 400
    sub[37386] = IFDRational(35, 1)
    sub[42036] = 'FE 24-70mm F2.8 GM II'
    image.save(path, format='JPEG', exif=exif)
    return path


def plain_jpeg(path, color='red'):
    Image.new('RGB', (64, 48), color).save(path, format='JPEG')
    return path


def wait_for(check, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(.05)
    raise AssertionError('timed out')


class CameraMetadataTests(unittest.TestCase):
    def test_shooting_parameters_are_formatted(self):
        with tempfile.TemporaryDirectory() as tmp:
            camera = read_metadata(camera_jpeg(Path(tmp) / 'A.JPG'))['camera']
        self.assertEqual(camera['make'], 'SONY')
        self.assertEqual(camera['model'], 'ILCE-7M5')
        self.assertEqual(camera['exposure'], '1/250 s')
        self.assertEqual(camera['aperture'], 'f/2.8')
        self.assertEqual(camera['iso'], '400')
        self.assertEqual(camera['focal_length'], '35 mm')
        self.assertEqual(camera['lens'], 'FE 24-70mm F2.8 GM II')

    def test_file_without_exif_has_no_camera(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(read_metadata(plain_jpeg(Path(tmp) / 'B.JPG')).get('camera'))


class LibraryCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'data'
        self.lib = Library(self.root)
        self.addCleanup(lambda: self.lib.closed or self.lib.close())

    def add(self, name, maker=plain_jpeg, color='red'):
        src = maker(Path(self.tmp.name) / name, color)
        self.lib.enqueue(src, name, 'generated culling fixture')
        return wait_for(lambda: next(iter(self.lib.rows('SELECT * FROM assets WHERE name=?', (name,))), None))


class FlagTests(LibraryCase):
    def test_flag_and_label_are_revisioned_and_do_not_touch_ratings(self):
        a = self.add('ONE.JPG')
        info = asset_flags.info(self.lib, a['id'])
        self.assertEqual((info['flag'], info['label'], info['flag_revision']), ('', '', 0))
        saved = asset_flags.set_flags(self.lib, {'id': a['id'], 'revision': 0, 'flag': 'pick'})
        self.assertEqual((saved['flag'], saved['flag_revision']), ('pick', 1))
        saved = asset_flags.set_flags(self.lib, {'id': a['id'], 'revision': 1, 'label': 'red'})
        self.assertEqual((saved['flag'], saved['label'], saved['flag_revision']), ('pick', 'red', 2))
        # An older window holding revision 1 cannot overwrite the newer mark.
        with self.assertRaisesRegex(ValueError, '其他窗口'):
            asset_flags.set_flags(self.lib, {'id': a['id'], 'revision': 1, 'flag': 'reject'})
        # Repeating the current value is a no-op, even from an old revision.
        self.assertEqual(asset_flags.set_flags(self.lib, {'id': a['id'], 'revision': 0, 'flag': 'pick'})['flag_revision'], 2)
        self.assertEqual(review_workspace.asset_info(self.lib, {'id': a['id']})['rating'], 0)
        self.assertFalse(self.lib.rows('SELECT * FROM asset_notes'))

    def test_invalid_requests_are_rejected(self):
        a = self.add('TWO.JPG')
        for bad in ({'id': a['id'], 'revision': 0}, {'id': a['id'], 'revision': 0, 'flag': 'star'},
                    {'id': a['id'], 'revision': 0, 'label': 'orange'}, {'id': a['id'], 'revision': -1, 'flag': 'pick'},
                    {'id': a['id'], 'revision': 0, 'flag': 'pick', 'extra': 1}, {'id': 'x', 'revision': 0, 'flag': 'pick'}):
            with self.assertRaises(ValueError):
                asset_flags.set_flags(self.lib, bad)
        with self.assertRaisesRegex(ValueError, '不在资料库'):
            asset_flags.set_flags(self.lib, {'id': '0' * 32, 'revision': 0, 'flag': 'pick'})

    def test_library_filters_by_flag_and_label_and_resets_paging_on_change(self):
        ids = [self.add('F%02d.JPG' % i, color=(i * 3, 10, 10))['id'] for i in range(63)]
        asset_flags.set_flags(self.lib, {'id': ids[0], 'revision': 0, 'flag': 'pick', 'label': 'blue'})
        asset_flags.set_flags(self.lib, {'id': ids[1], 'revision': 0, 'flag': 'reject'})
        page = asset_catalog.asset_page(self.lib, {'flag_filter': 'pick'})
        self.assertEqual([r['id'] for r in page['assets']], [ids[0]])
        self.assertEqual(page['assets'][0]['label'], 'blue')
        self.assertEqual(asset_catalog.asset_page(self.lib, {'flag_filter': 'reject'})['total'], 1)
        self.assertEqual(asset_catalog.asset_page(self.lib, {'flag_filter': 'unflagged'})['total'], 61)
        self.assertEqual(asset_catalog.asset_page(self.lib, {'label_filter': 'blue'})['total'], 1)
        self.assertEqual(asset_catalog.asset_page(self.lib, {'label_filter': 'none'})['total'], 62)
        first = asset_catalog.asset_page(self.lib, {'flag_filter': 'unflagged'})
        self.assertIsNotNone(first['next_cursor'])
        asset_flags.set_flags(self.lib, {'id': ids[-1], 'revision': 0, 'flag': 'pick'})
        second = asset_catalog.asset_page(self.lib, {'flag_filter': 'unflagged', 'upper': first['upper'],
                                                     'before': first['next_cursor'],
                                                     'notes_revision': first['notes_revision']})
        self.assertTrue(second['reset'])
        for bad in ({'flag_filter': 'star'}, {'label_filter': 'orange'}):
            with self.assertRaises(ValueError):
                asset_catalog.asset_page(self.lib, bad)


class CameraRecordTests(LibraryCase):
    def test_details_show_camera_recorded_at_archive_time(self):
        a = self.add('A7M5_0001.JPG', maker=camera_jpeg)
        camera = asset_catalog.asset_details(self.lib, {'id': a['id']})['asset']['camera']
        self.assertEqual(camera['model'], 'ILCE-7M5')
        self.assertEqual(camera['exposure'], '1/250 s')

    def test_maintenance_backfills_assets_archived_by_older_builds_only(self):
        a = self.add('OLD.JPG', maker=camera_jpeg)
        self.lib.close()
        db = sqlite3.connect(self.root / 'library.sqlite3')
        db.execute('ALTER TABLE assets DROP COLUMN camera')
        db.execute("DELETE FROM app_meta WHERE key='maintenance_upto'")
        db.execute('PRAGMA user_version=1'); db.commit(); db.close()
        self.lib = Library(self.root)
        self.addCleanup(lambda: self.lib.closed or self.lib.close())
        # A row written later by another code path keeps its value untouched.
        src = camera_jpeg(Path(self.tmp.name) / 'NEW.JPG')
        self.lib.execute("INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,backup) "
                         "VALUES(?,?,?,?,?,?,?,?,?,?)", ('e' * 32, 'f' * 64, 'NEW.JPG', str(src), 1, '', '', 'x', 'image', 'disabled'))
        self.lib._maintenance()  # the background pass may already be on it
        wait_for(lambda: self.lib.asset(a['id'])['camera'] != '')
        self.assertEqual(json.loads(self.lib.asset(a['id'])['camera'])['iso'], '400')
        self.assertEqual(self.lib.asset('e' * 32)['camera'], '')


class NativePreviewTests(unittest.TestCase):
    def test_supported_extensions(self):
        for name in ('a.HIF', 'b.heic', 'c.HEIF', 'd.MP4', 'e.mov'):
            self.assertTrue(native_preview.supported(name), name)
        for name in ('a.jpg', 'b.ARW', 'c.avi'):
            self.assertFalse(native_preview.supported(name), name)

    def test_other_platforms_keep_the_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(native_preview.sys, 'platform', 'linux'), \
                patch.object(native_preview.subprocess, 'run') as run:
            source = Path(tmp) / 'a.HIF'; source.write_bytes(b'not really heif')
            self.assertFalse(native_preview.make_preview(source, Path(tmp) / 'p.jpg', tmp))
            run.assert_not_called()
            self.assertFalse((Path(tmp) / 'p.jpg').exists())

    def test_heif_through_sips_writes_preview_and_leaves_original(self):
        def fake_sips(cmd, **kwargs):
            Image.new('RGB', (1440, 960), 'blue').save(cmd[cmd.index('--out') + 1], format='JPEG')
        with tempfile.TemporaryDirectory() as tmp, patch.object(native_preview.sys, 'platform', 'darwin'), \
                patch.object(native_preview, '_tool', return_value='/usr/bin/sips'), \
                patch.object(native_preview.subprocess, 'run', side_effect=fake_sips) as run:
            source = Path(tmp) / 'a.HIF'; source.write_bytes(b'original bytes')
            target = Path(tmp) / 'p.jpg'
            self.assertTrue(native_preview.make_preview(source, target, tmp))
            self.assertEqual(run.call_args[0][0][:3], ['/usr/bin/sips', '-s', 'format'])
            with Image.open(target) as im:
                self.assertLessEqual(im.size[0], 720)
            self.assertEqual(source.read_bytes(), b'original bytes')
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ['a.HIF', 'p.jpg'])

    def test_video_poster_and_failures(self):
        def fake_ql(cmd, **kwargs):
            Image.new('RGB', (720, 405), 'gray').save(Path(cmd[cmd.index('-o') + 1]) / 'v.mov.png')
        with tempfile.TemporaryDirectory() as tmp, patch.object(native_preview, '_tool', return_value='/usr/bin/qlmanage'):
            source = Path(tmp) / 'v.mov'; source.write_bytes(b'mov')
            with patch.object(native_preview.subprocess, 'run', side_effect=fake_ql):
                self.assertTrue(native_preview.make_preview(source, Path(tmp) / 'v.jpg', tmp))
            with patch.object(native_preview.subprocess, 'run', side_effect=subprocess.TimeoutExpired('ql', 20)):
                self.assertFalse(native_preview.make_preview(source, Path(tmp) / 'w.jpg', tmp))
            with patch.object(native_preview.subprocess, 'run'):
                self.assertFalse(native_preview.make_preview(source, Path(tmp) / 'x.jpg', tmp))


class SchemaTests(unittest.TestCase):
    def test_version_one_library_gets_camera_column_after_upgrade_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'data'
            lib = Library(root); lib.close()
            db = sqlite3.connect(root / 'library.sqlite3')
            db.execute('PRAGMA user_version=1'); db.commit(); db.close()
            lib = Library(root)
            try:
                self.assertEqual(lib.db.execute('PRAGMA user_version').fetchone()[0], db_backup.SCHEMA_VERSION)
                self.assertIn('camera', {r[1] for r in lib.db.execute('PRAGMA table_info(assets)')})
                self.assertTrue([i for i in db_backup.listing(root) if i['reason'] == 'upgrade'])
            finally:
                lib.close()


class FrontendTextTests(unittest.TestCase):
    def test_non_raw_ratings_do_not_promise_xmp(self):
        web = Path(__file__).resolve().parents[1] / 'web'
        app = (web / 'app.js').read_text(encoding='utf-8')
        self.assertIn("a.kind==='raw'?`<span class=\"asset-xmp-state\" data-xmp-asset", app)
        self.assertNotIn('评级后自动保存 XMP</span>`:`<span class="asset-xmp-state', app)
        self.assertIn("a.kind==='raw'?' · RAW 旁车自动保存", (web / 'review.js').read_text(encoding='utf-8'))
        self.assertIn("asset.kind!=='raw'", (web / 'designs.js').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
