"""Generated metadata fixtures; no camera, mounted card or private originals."""
import io
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from core import Library, digest


def media(fmt='JPEG', nested=None, legacy=None, modified=None, color='blue'):
    exif = Image.Exif()
    if nested is not None:
        exif[34665] = {36867: nested}
    if legacy is not None:
        exif[36867] = legacy
    if modified is not None:
        exif[306] = modified
    out = io.BytesIO()
    # TIFF's writer needs a serialized nested IFD with resolvable offsets.
    Image.new('RGB', (100, 80), color).save(out, fmt, exif=exif.tobytes())
    return out.getvalue()


class CaptureDateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.lib = Library(Path(self.temp.name) / 'data')
        self.lib.stop.set()
        self.lib.backup_wake.set()
        self.lib.thread.join()
        self.lib.backup_thread.join()
        self.lib.settings({'archive_layout': 'date_media'})

    def tearDown(self):
        self.lib.close()
        self.temp.cleanup()

    def ingest(self, body, name='TEST.JPG'):
        incoming = self.lib.root / 'inbox' / uuid.uuid4().hex
        incoming.write_bytes(body)
        rid = self.lib.enqueue(incoming, name, 'generated capture-date fixture')
        self.lib._ingest(rid)
        receipt = self.lib.rows('SELECT * FROM receipts WHERE id=?', (rid,))[0]
        asset = self.lib.rows('SELECT * FROM assets WHERE name=?', (name,))[0]
        self.assertEqual(Path(asset['path']).read_bytes(), body)
        self.assertEqual(digest(asset['path']), asset['sha'])
        return receipt, asset

    def test_standard_nested_original_wins_over_legacy_and_modification_dates(self):
        for fmt, ext in [('JPEG', 'JPG'), ('PNG', 'PNG'), ('TIFF', 'TIFF')]:
            with self.subTest(fmt=fmt):
                body = media(fmt, nested='2024:06:07 10:11:12',
                             legacy='2023:01:02 03:04:05', modified='2026:09:10 11:12:13')
                receipt, asset = self.ingest(body, 'nested.' + ext)
                self.assertEqual(receipt['status'], 'done')
                self.assertEqual(asset['captured'], '2024-06-07T10:11:12')
                self.assertEqual(Path(asset['path']).parent,
                                 Path(self.lib.config['library']) / '2024' / '2024-06-07' / 'Photos')

    def test_malformed_nested_date_uses_valid_legacy_original(self):
        receipt, asset = self.ingest(media(nested='not a capture date',
                                          legacy='2023:02:03 04:05:06',
                                          modified='2026:09:10 11:12:13'))
        self.assertEqual(receipt['status'], 'done')
        self.assertEqual(asset['captured'], '2023-02-03T04:05:06')

    def test_nested_ifd_read_error_does_not_discard_original(self):
        body = media(legacy='2023:02:03 04:05:06')
        original = Image.Exif.get_ifd
        def broken_optional_ifd(exif, tag):
            if tag == 34665:
                raise ValueError('generated malformed Exif IFD')
            return original(exif, tag)
        with patch.object(Image.Exif, 'get_ifd', broken_optional_ifd):
            receipt, asset = self.ingest(body)
        self.assertEqual(receipt['status'], 'done')
        self.assertEqual(asset['captured'], '2023-02-03T04:05:06')

    def test_modification_timestamp_alone_uses_receipt_day(self):
        receipt, asset = self.ingest(media(modified='2001:01:02 03:04:05'))
        self.assertEqual(receipt['status'], 'done')
        self.assertEqual(asset['captured'], '')
        self.assertEqual(Path(asset['path']).parent,
                         Path(self.lib.config['library']) / receipt['created'][:4] /
                         receipt['created'][:10] / 'Photos')

    def test_missing_and_invalid_original_dates_use_receipt_day(self):
        for name, body in [('unknown.JPG', media()),
                           ('invalid.JPG', media(nested='2024:99:99 25:61:61',
                                                 legacy='also invalid', modified='2001:01:02 03:04:05'))]:
            with self.subTest(name=name):
                receipt, asset = self.ingest(body, name)
                self.assertEqual(receipt['status'], 'done')
                self.assertEqual(asset['captured'], '')
                self.assertEqual(Path(asset['path']).parent.name, 'Photos')
                self.assertEqual(Path(asset['path']).parent.parent.name, receipt['created'][:10])

    def test_duplicate_keeps_original_archive_and_settings(self):
        body = media(nested='2024:06:07 10:11:12')
        first, asset = self.ingest(body)
        settings_sha = digest(self.lib.config_path)
        duplicate, again = self.ingest(body)
        self.assertEqual(first['status'], 'done')
        self.assertEqual(duplicate['status'], 'duplicate')
        self.assertEqual(asset, again)
        self.assertEqual(len(self.lib.rows('SELECT * FROM assets')), 1)
        self.assertEqual(digest(self.lib.config_path), settings_sha)

    def test_fragment_cleanup_still_requires_complete_matching_archive(self):
        body = media(nested='2024:06:07 10:11:12')
        tracked = self.lib.root / 'inbox' / uuid.uuid4().hex / ('transfer-' + uuid.uuid4().hex) / 'TEST.JPG'
        tracked.parent.mkdir(parents=True)
        tracked.write_bytes(body[:-100])
        self.lib.fragments.register_closed(tracked)
        unknown = tracked.with_name('unknown.JPG')
        unknown.write_bytes(body[:-100])
        self.assertEqual(self.lib.fragments.cleanup(), [])
        receipt, asset = self.ingest(body)
        self.assertEqual(receipt['status'], 'done')
        self.assertEqual(len(self.lib.fragments.cleanup()), 1)
        self.assertFalse(tracked.exists())
        self.assertTrue(unknown.exists())
        self.assertEqual(Path(asset['path']).read_bytes(), body)

    def test_recovery_keeps_legacy_record_date_and_preserves_changed_original(self):
        for damaged, color in [(False, 'red'), (True, 'green')]:
            with self.subTest(damaged=damaged):
                name = 'legacy-' + str(damaged) + '.JPG'
                body = media(nested='2024:06:07 10:11:12', color=color)
                _, asset = self.ingest(body, name)
                # Generated old-style record: its original reader missed the
                # nested date and archived using the old receipt calendar day.
                legacy_folder = Path(self.lib.config['library']) / '2020' / '2020-07-08' / 'Photos'
                legacy_folder.mkdir(parents=True, exist_ok=True)
                old_path = legacy_folder / Path(asset['path']).name
                Path(asset['path']).rename(old_path)
                self.lib.execute('UPDATE assets SET path=?,captured=?,created=? WHERE id=?',
                                 (str(old_path), '', '2020-07-08T09:10:11', asset['id']))
                if damaged:
                    old_path.write_bytes(b'generated externally changed original')
                else:
                    old_path.unlink()
                receipt, recovered = self.ingest(body, name)
                self.assertEqual(receipt['status'], 'done')
                self.assertEqual(recovered['captured'], '')
                self.assertEqual(recovered['created'], '2020-07-08T09:10:11')
                self.assertEqual(Path(recovered['path']).parent, legacy_folder)
                if damaged:
                    self.assertNotEqual(recovered['path'], str(old_path))
                    self.assertEqual(old_path.read_bytes(), b'generated externally changed original')
                else:
                    self.assertEqual(recovered['path'], str(old_path))


if __name__ == '__main__':
    unittest.main()
