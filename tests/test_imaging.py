import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cv2
import numpy as np
from PIL import Image
from core import Library
from imaging import Composer, align_to, encode, linear


class ImagingTests(unittest.TestCase):
    def test_linear_blend_is_not_gamma_average(self):
        black = np.zeros((1, 1, 3), np.uint8)
        white = np.full_like(black, 255)
        value = int(encode((linear(black)+linear(white))/2)[0, 0, 0])
        self.assertTrue(187 <= value <= 188)

    def test_alignment_recovers_translation(self):
        rng = np.random.default_rng(12)
        a = rng.integers(0, 256, (360, 520, 3), dtype=np.uint8)
        a = cv2.GaussianBlur(a, (3, 3), .7)
        b = cv2.warpAffine(a, np.float32([[1, 0, 8], [0, 1, -5]]), (520, 360))
        restored, valid, transform = align_to(a, b)
        self.assertAlmostEqual(transform[0][2], -8, delta=.5)
        self.assertAlmostEqual(transform[1][2], 5, delta=.5)
        self.assertLess(np.abs(restored[valid].astype(float)-a[valid]).mean(), 3)

    def test_export_recipe_and_portrait_roi(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Library(Path(tmp)/'data')
            try:
                for n, color in enumerate(['red', 'blue']):
                    p = lib.root/'inbox'/f'{n}.png'
                    Image.new('RGB', (200, 120), color).save(p)
                    lib.enqueue(p, p.name, 'test')
                lib.pending.join()
                ids = [a['id'] for a in lib.rows('SELECT id FROM assets ORDER BY created,rowid')]
                comp = Composer(lib)
                for mode in ['long', 'portrait']:
                    jid = comp.submit({'ids':ids,'mode':mode,'align':False,'roi':[.25,.25,.75,.75]})
                    for _ in range(100):
                        row = lib.rows('SELECT * FROM jobs WHERE id=?', (jid,))[0]
                        if row['status'] in ('done','error'): break
                        time.sleep(.05)
                    self.assertEqual(row['status'], 'done', row['error'])
                    out = np.array(Image.open(row['output']))
                    self.assertTrue(Path(row['output']).with_suffix('.json').is_file())
                    if mode == 'portrait':
                        self.assertGreater(int(out[60,100,2]), 240)
                        self.assertGreater(int(out[5,5,0]), 240)
            finally:
                lib.close()


if __name__ == '__main__':
    unittest.main()
