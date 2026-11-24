"""Generated Sony containers verify native embedded-JPEG viewing."""
import hashlib
import io
from pathlib import Path
import random
import struct
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageOps

from review_image import render


def jpeg(size, *, orientation=None, noise=False):
    if noise:
        generator = random.Random(3411)
        pixels = bytes(generator.randrange(256) for _ in range(size[0] * size[1] * 3))
        image = Image.frombytes('RGB', size, pixels)
    else:
        image = Image.new('RGB', size, (43, 107, 151))
    exif = Image.Exif()
    if orientation is not None:
        exif[274] = orientation
    out = io.BytesIO()
    image.save(out, 'JPEG', quality=95, exif=exif)
    return out.getvalue()


def arw(previews, orientation=1, bad_offset=False):
    # Root IFD identifies Sony and the first JPEG; later IFDs inherit orientation.
    counts = [4] + [2] * (len(previews) - 1)
    offsets = []
    position = 8
    for count in counts:
        offsets.append(position)
        position += 2 + count * 12 + 4
    make_offset = position
    position += 5
    jpeg_offsets = []
    for payload in previews:
        jpeg_offsets.append(position)
        position += len(payload)

    def entry(tag, kind, count, value):
        return struct.pack('<HHII', tag, kind, count, value)

    parts = [b'II', struct.pack('<HI', 42, 8)]
    for index, (count, offset, payload) in enumerate(zip(counts, jpeg_offsets, previews)):
        entries = []
        if index == 0:
            entries.extend((entry(271, 2, 5, make_offset), entry(274, 3, 1, orientation)))
        entries.extend((entry(513, 4, 1, position + 100 if bad_offset else offset),
                        entry(514, 4, 1, len(payload))))
        following = offsets[index + 1] if index + 1 < len(offsets) else 0
        parts.extend((struct.pack('<H', count), b''.join(entries), struct.pack('<I', following)))
    return b''.join((*parts, b'SONY\x00', *previews))


def scan_payload(data):
    return data[data.index(b'\xff\xda'):]


class RawHQReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def request(self, payload):
        source = self.root / 'HQ.ARW'
        source.write_bytes(payload)
        return dict(path=str(source), bytes=len(payload),
                    sha=hashlib.sha256(payload).hexdigest(), kind='raw')

    def render_fallback(self, request):
        with tempfile.TemporaryDirectory() as output, patch.dict('sys.modules', {'rawpy': None}):
            result = render(request, output)
            display = (Path(output) / 'display').read_bytes()
        return result, display

    def test_largest_native_preview_and_root_rotation_reach_display_jpeg(self):
        small = jpeg((320, 200), noise=True)
        native = jpeg((1600, 900))
        self.assertGreater(len(small), len(native))
        for orientation, expected in ((1, (1600, 900)), (6, (900, 1600)), (8, (900, 1600))):
            with self.subTest(orientation=orientation):
                payload = arw([small, native], orientation)
                request = self.request(payload)
                result, display = self.render_fallback(request)
                self.assertEqual(result['kind'], 'embedded')
                self.assertEqual(result['mime'], 'image/jpeg')
                self.assertEqual((result['width'], result['height']), expected)
                with Image.open(io.BytesIO(display)) as image:
                    self.assertEqual(image.size, (1600, 900))
                    with ImageOps.exif_transpose(image) as oriented:
                        self.assertEqual(oriented.size, expected)
                self.assertEqual(scan_payload(display), scan_payload(native))
                self.assertEqual(Path(request['path']).read_bytes(), payload)

    def test_embedded_orientation_is_applied_once_and_scan_bytes_are_preserved(self):
        native = jpeg((1600, 900), orientation=6)
        request = self.request(arw([native], orientation=6))
        result, display = self.render_fallback(request)
        self.assertEqual((result['width'], result['height']), (900, 1600))
        self.assertEqual(display, native)
        with Image.open(io.BytesIO(display)) as image:
            self.assertEqual(image.getexif().get(274), 6)
            with ImageOps.exif_transpose(image) as oriented:
                self.assertEqual(oriented.size, (900, 1600))

    def test_invalid_candidate_yields_the_next_valid_native_preview(self):
        native = jpeg((1600, 900))
        request = self.request(arw([b'\xff\xd8invalid JPEG', native]))
        result, display = self.render_fallback(request)
        self.assertEqual((result['width'], result['height']), (1600, 900))
        self.assertEqual(scan_payload(display), scan_payload(native))

    def test_out_of_range_preview_and_source_mismatch_never_change_original(self):
        payload = arw([jpeg((1600, 900))], bad_offset=True)
        request = self.request(payload)
        with self.assertRaises((ValueError, ImportError, OSError)):
            self.render_fallback(request)
        self.assertEqual(Path(request['path']).read_bytes(), payload)
        request['sha'] = '0' * 64
        with self.assertRaisesRegex(ValueError, '内容已变化'):
            self.render_fallback(request)
        self.assertEqual(Path(request['path']).read_bytes(), payload)
