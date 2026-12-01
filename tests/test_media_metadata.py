"""Generated headers/videos only; never real camera or private-media evidence."""
import io
import hashlib
import shutil
import struct
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from media_metadata import read_metadata


def jpeg(captured='2025:06:07 00:10:11', offset='+11:00', rating=None, fmt='JPEG'):
    exif = Image.Exif()
    if captured:
        exif[34665] = {36867: captured}
        if offset:
            exif[34665][36881] = offset
    exif[306] = '2001:01:02 03:04:05'
    if rating is not None:
        exif[18246] = rating
    output = io.BytesIO()
    Image.new('RGB', (96, 64), 'blue').save(output, fmt, exif=exif.tobytes())
    return output.getvalue()


def atom(tag, data):
    return struct.pack('>I4s', len(data) + 8, tag) + data


def keys_metadata(value):
    key = b'com.apple.quicktime.creationdate'
    keys = atom(b'keys', b'\x00' * 4 + struct.pack('>I', 1) +
                struct.pack('>I4s', len(key) + 8, b'mdta') + key)
    data = atom(b'data', struct.pack('>II', 1, 0) + value.encode())
    items = atom(b'ilst', atom(struct.pack('>I', 1), data))
    return atom(b'meta', b'\x00' * 4 + keys + items)


def xml_date(value, namespace='urn:schemas-professionalDisc:nonRealTimeMeta:ver.2.00'):
    return ('<NonRealTimeMeta xmlns="' + namespace + '"><CreationDate value="' + value +
            '"/></NonRealTimeMeta>').encode()


class MetadataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name, body):
        path = self.root / name
        path.write_bytes(body)
        return path

    def test_jpeg_png_nested_original_offset_keeps_camera_calendar_day(self):
        for fmt, name in [('JPEG', 'photo.JPG'), ('PNG', 'photo.PNG'), ('TIFF', 'photo.TIFF')]:
            with self.subTest(fmt=fmt):
                result = read_metadata(self.write(name, jpeg(fmt=fmt, rating=4)))
                self.assertEqual(result['captured'], '2025-06-07T00:10:11+11:00')
                self.assertEqual(result['captured'][:10], '2025-06-07')
                self.assertEqual(result['date_source'], 'Exif.DateTimeOriginal')
                self.assertEqual(result['rating'], 4)
                self.assertIsNone(result['protected'])

    def test_generated_tiff_based_raw_metadata_not_raw_decode(self):
        exif = Image.Exif()
        exif[34665] = {36867: '2025:06:07 23:59:58', 36881: '-07:00'}
        header = exif.tobytes()[6:]
        for extension in ('ARW', 'NEF', 'DNG', 'CR2'):
            with self.subTest(extension=extension):
                result = read_metadata(self.write('fixture.' + extension, header))
                self.assertEqual(result['captured'], '2025-06-07T23:59:58-07:00')

    def test_modification_date_and_file_mtime_never_become_capture_date(self):
        result = read_metadata(self.write('unknown.JPG', jpeg(captured=None)))
        self.assertEqual(result['captured'], '')
        self.assertEqual(result['date_source'], 'unknown')

    def test_malformed_original_and_oversized_tiff_payload_are_unknown(self):
        result = read_metadata(self.write('bad.JPG', jpeg(captured='2025:99:99 25:61:61')))
        self.assertEqual(result['captured'], '')
        body = b'II*\x00' + struct.pack('<I', 8) + struct.pack('<H', 1)
        body += struct.pack('<HHII', 36867, 2, 0xffffffff, 100) + b'\x00' * 4
        result = read_metadata(self.write('oversized.ARW', body))
        self.assertEqual(result['captured'], '')

    def test_integer_bmff_create_date_is_ambiguous_not_guessed_local(self):
        seconds = int((datetime(2025, 6, 6, 13, 10) - datetime(1904, 1, 1)).total_seconds())
        body = atom(b'moov', atom(b'mvhd', b'\x00' * 4 + struct.pack('>I', seconds) + b'\x00' * 8))
        result = read_metadata(self.write('integer.MP4', body))
        self.assertEqual(result['captured'], '')
        self.assertEqual(result['ambiguous_create_times'], ['2025-06-06T13:10:00'])
        self.assertTrue(result['warnings'])

    def test_bmff_explicit_offset_keeps_day_and_missing_offset_is_unknown(self):
        for value, expected in [('2025-06-07T00:10:11+11:00', '2025-06-07T00:10:11+11:00'),
                                ('2025-06-07T00:10:11', '')]:
            with self.subTest(value=value):
                result = read_metadata(self.write('keys.MOV', atom(b'moov', keys_metadata(value))))
                self.assertEqual(result['captured'], expected)

    def test_sony_matching_xml_is_read_only_and_preserves_offset(self):
        path = self.write('C0001.MP4', b'generated opaque transport fixture')
        sidecar = self.write('C0001M01.XML', xml_date('2025-06-07T00:10:11+11:00'))
        before = sidecar.read_bytes()
        result = read_metadata(path)
        self.assertEqual(result['captured'], '2025-06-07T00:10:11+11:00')
        self.assertEqual(result['date_source'], 'Sony.XML.CreationDate')
        self.assertEqual(sidecar.read_bytes(), before)

    def test_unmatched_invalid_namespace_entity_and_conflicting_sidecars_are_unknown(self):
        path = self.write('C0001.MP4', b'generated opaque fixture')
        self.write('C0002M01.XML', xml_date('2025-06-07T00:10:11+11:00'))
        self.assertEqual(read_metadata(path)['captured'], '')
        self.write('C0001M01.XML', xml_date('2025-06-07T00:10:11+11:00', namespace='urn:untrusted:other'))
        self.assertEqual(read_metadata(path)['captured'], '')
        self.write('C0001M01.XML', b'<!DOCTYPE x [<!ENTITY y "2025-06-07">]><x>&y;</x>')
        self.assertEqual(read_metadata(path)['captured'], '')
        self.write('C0001M01.XML', xml_date('2025-06-07T00:10:11+11:00'))
        self.write('C0001.XML', xml_date('2025-06-08T00:10:11+11:00'))
        self.assertEqual(read_metadata(path)['captured'], '')

    def test_unknown_heif_and_protection_not_inferred_from_read_only_mode(self):
        path = self.write('unknown.HEIF', b'generated unknown HEIF header')
        path.chmod(0o444)
        result = read_metadata(path)
        self.assertEqual(result['captured'], '')
        self.assertIsNone(result['protected'])

    def test_generated_decodable_mp4_with_explicit_creation_key(self):
        import cv2
        path = self.root / 'generated.MP4'
        # Four generated solid-color frames. Import does not encode video, so
        # this fixed, decodable fixture must not require a runtime encoder.
        fixture = Path(__file__).parent/'fixtures/generated-four-frames.mp4'
        self.assertEqual(hashlib.sha256(fixture.read_bytes()).hexdigest(),
                         'e7658786c8f9e78f86929a36fb987f85a339a90d9e0341fdcc9f3b6019d53979')
        shutil.copyfile(fixture, path)
        with path.open('ab') as out:
            out.write(keys_metadata('2025-06-07T00:10:11+11:00'))
        capture = cv2.VideoCapture(str(path))
        count = 0
        while capture.read()[0]:
            count += 1
        capture.release()
        self.assertEqual(count, 4)
        self.assertEqual(read_metadata(path)['captured'], '2025-06-07T00:10:11+11:00')


if __name__ == '__main__':
    unittest.main()
