import hashlib
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import Library
from imaging import Composer


class RecipeReplayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='photodock-recipe-replay-')
        self.lib = Library(Path(self.tmp.name) / 'data')
        yy, xx = np.indices((1000, 1600))
        for i in range(2):
            pixels = np.stack(((xx // 11 + i * 80) % 256,
                               (yy // 7 + i * 35) % 256,
                               ((xx + yy) // 9 + i * 55) % 256), axis=-1).astype(np.uint8)
            path = self.lib.root / 'inbox' / ('generated-' + str(i) + '.png')
            Image.fromarray(pixels).save(path)
            self.lib.enqueue(path, path.name, 'generated recipe replay fixture')
        self.lib.pending.join()
        self.assets = self.lib.rows('SELECT * FROM assets ORDER BY rowid')
        self.ids = [row['id'] for row in self.assets]
        self.original_hashes = {row['path']: hashlib.sha256(Path(row['path']).read_bytes()).hexdigest()
                                for row in self.assets}
        self.composer = Composer(self.lib)

    def tearDown(self):
        self.lib.close()
        self.tmp.cleanup()

    def complete(self, params):
        jid = self.composer.submit(params)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            row = self.lib.rows('SELECT * FROM jobs WHERE id=?', (jid,))[0]
            if row['status'] in ('done', 'error') and not self.composer.busy.locked():
                break
            time.sleep(.02)
        self.assertEqual(row['status'], 'done', row['error'])
        path = Path(row['output'])
        recipe = json.loads(path.with_suffix('.json').read_text())
        with Image.open(path) as image:
            pixels = np.asarray(image.convert('RGB')).copy()
        return jid, path, recipe, pixels

    def assert_originals_unchanged(self):
        for path, digest in self.original_hashes.items():
            self.assertEqual(hashlib.sha256(Path(path).read_bytes()).hexdigest(), digest)

    def test_full_png_saved_recipe_repeats_pixels_order_region_and_export_params(self):
        params = {'ids': list(reversed(self.ids)), 'mode': 'portrait', 'align': False,
                  'roi': [.25, .2, .75, .8], 'feather': .2, 'format': 'png', 'preview': False}
        first_id, first_path, saved, first_pixels = self.complete(params)
        self.assertEqual(saved['ids'], params['ids'])
        self.assertEqual(saved['roi'], params['roi'])
        self.assertEqual(saved['feather'], .2)
        self.assertFalse(saved['align'])
        self.assertEqual(saved['format'], 'png')
        self.assertEqual((saved['width'], saved['height']), (1600, 1000))
        self.assertEqual([row['sha'] for row in saved['inputs']],
                         [self.lib.asset(aid)['sha'] for aid in params['ids']])
        first_file_hash = hashlib.sha256(first_path.read_bytes()).hexdigest()
        second_id, second_path, replayed, second_pixels = self.complete(saved)
        self.assertNotEqual(first_id, second_id)
        self.assertNotEqual(first_path, second_path)
        np.testing.assert_array_equal(first_pixels, second_pixels)
        for key in ['ids', 'mode', 'align', 'roi', 'protect_roi', 'feather', 'format', 'preview', 'inputs']:
            self.assertEqual(saved[key], replayed[key], key)
        self.assertEqual(hashlib.sha256(first_path.read_bytes()).hexdigest(), first_file_hash)
        self.assert_originals_unchanged()

    def test_preview_recipe_repeats_actual_jpeg_and_preserves_original_request(self):
        params = {'ids': self.ids[:], 'mode': 'long', 'align': False, 'fusion': 'smooth',
                  'feather': .08, 'format': 'png', 'preview': True}
        first_id, first_path, saved, first_pixels = self.complete(params)
        self.assertEqual(params['format'], 'png', 'Submission must not mutate the caller draft')
        self.assertEqual(saved['format'], 'jpg', 'Preview records its actual JPEG output')
        self.assertTrue(saved['preview'])
        self.assertEqual((saved['width'], saved['height']), (1400, 875))
        second_id, second_path, replayed, second_pixels = self.complete(saved)
        self.assertNotEqual(first_id, second_id)
        np.testing.assert_array_equal(first_pixels, second_pixels)
        self.assertEqual(saved['ids'], replayed['ids'])
        self.assertEqual(saved['format'], replayed['format'])
        self.assertEqual(saved['feather'], replayed['feather'])
        self.assert_originals_unchanged()
