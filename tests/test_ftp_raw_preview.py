"""Generated classic TIFF/ARW containers over real loopback FTP."""
import ftplib
import io
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from core import Library, digest
from receiver import Receiver


def arw_fixture(*, capture='2025:06:07 23:59:58', orientation=6, bad_offset=False):
    jpeg = io.BytesIO()
    Image.new('RGB', (1600, 1000), 'green').save(jpeg, 'JPEG')
    preview = jpeg.getvalue()
    make = b'SONY\x00'
    date = capture.encode('ascii') + b'\x00'
    root_offset = 8
    make_offset = root_offset + 2 + 5 * 12 + 4
    exif_offset = make_offset + len(make)
    date_offset = exif_offset + 2 + 12 + 4
    jpeg_offset = date_offset + len(date)

    def entry(tag, kind, count, value):
        return struct.pack('<HHII', tag, kind, count, value)

    return b''.join((
        b'II', struct.pack('<HIH', 42, root_offset, 5),
        entry(271, 2, len(make), make_offset),
        entry(274, 3, 1, orientation),
        entry(513, 4, 1, jpeg_offset + (len(preview) if bad_offset else 0)),
        entry(514, 4, 1, len(preview)),
        entry(34665, 4, 1, exif_offset),
        bytes(4), make,
        struct.pack('<H', 1), entry(36867, 2, len(date), date_offset), bytes(4),
        date, preview,
    ))


class FTPRawPreviewTests(unittest.TestCase):
    def test_captures_date_shows_preview_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as directory:
            lib = Library(Path(directory) / 'data')
            receiver = Receiver(lib)
            lib.config.update(passive_start=0, passive_end=0)
            lib.settings({'archive_layout': 'date_media'})
            try:
                receiver.start('127.0.0.1', 0)
                port = receiver.server.socket.getsockname()[1]
                with patch.dict('sys.modules', {'rawpy': None}), ftplib.FTP() as client:
                    client.connect('127.0.0.1', port, timeout=5)
                    client.login(lib.config['username'], lib.config['password'])
                    valid = arw_fixture()
                    invalid = arw_fixture(capture='2025:99:99 23:59:58', bad_offset=True)
                    for name, payload in [('HQ.ARW', valid), ('HQ.ARW', valid), ('BAD.ARW', invalid)]:
                        self.assertTrue(client.storbinary(f'STOR {name}', io.BytesIO(payload)).startswith('226'))
                    lib.pending.join()
                assets = {asset['name']: asset for asset in lib.rows('SELECT * FROM assets')}
                self.assertEqual(set(assets), {'HQ.ARW', 'BAD.ARW'})
                supported = assets['HQ.ARW']
                self.assertEqual(supported['captured'], '2025-06-07T23:59:58')
                self.assertEqual(Path(supported['path']).parent,
                                 Path(lib.config['library']) / '2025/2025-06-07/Photos')
                self.assertEqual(supported['preview'], 1)
                with Image.open(lib.root / 'previews' / (supported['id'] + '.jpg')) as image:
                    self.assertEqual(image.format, 'JPEG')
                    self.assertLessEqual(image.width, 720)
                    self.assertLessEqual(image.height, 540)
                    self.assertGreater(image.height, image.width)
                    image.load()
                unsupported = assets['BAD.ARW']
                self.assertEqual(unsupported['captured'], '')
                self.assertEqual(Path(unsupported['path']).parent.parent.name,
                                 unsupported['created'][:10])
                self.assertEqual(unsupported['preview'], 0)
                for asset, payload in [(supported, valid), (unsupported, invalid)]:
                    self.assertEqual(Path(asset['path']).read_bytes(), payload)
                    self.assertEqual(asset['sha'], digest(asset['path']))
                self.assertCountEqual([r['status'] for r in lib.rows('SELECT status FROM receipts')],
                                      ['done', 'duplicate', 'done'])
            finally:
                receiver.stop()
                lib.close()
