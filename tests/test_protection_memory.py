"""Bounded protection must retain v0.4.17 pixels and photographer intent."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'tests'/'baselines'))
from core import Library, digest
from imaging import Composer, encode, linear, protect_reference
from protection_baseline_v0417 import protect_reference as previous, region_mask
from reproduce_long_v04 import scene


class ProtectionMemoryTests(unittest.TestCase):
    def test_full_float_and_encoded_pixels_match_frozen_arithmetic(self):
        rng = np.random.default_rng(41903)
        for h, w in ((1,1), (2,3), (129,257), (301,199), (17,501)):
            ref = rng.integers(0,256,(h,w,3),dtype=np.uint8)
            ref[0,0] = [0,128,255]
            original = ref.copy()
            source = rng.random((h,w,3),dtype=np.float32)
            for roi in ([0,0,1,1], [.137,.093,.853,.957], [0,.2,.25,1], [.49,.49,.52,.52]):
                for feather in (0, .01, .13, .25):
                    with self.subTest(shape=(h,w), roi=roi, feather=feather):
                        try:
                            expected = previous(source,ref,roi,feather)
                        except ValueError:
                            with self.assertRaises(ValueError):
                                protect_reference(source.copy(),ref,roi,feather)
                            continue
                        actual = source.copy()
                        self.assertIs(protect_reference(actual,ref,roi,feather), actual)
                        np.testing.assert_array_equal(actual,expected)
                        np.testing.assert_array_equal(encode(actual),encode(expected))
                        mask = region_mask(h,w,roi,feather)
                        np.testing.assert_array_equal(actual[mask==0],source[mask==0])
                        np.testing.assert_array_equal(actual[mask==1],linear(ref)[mask==1])
                        np.testing.assert_array_equal(ref,original)

    def test_reference_is_read_only_and_non_contiguous_roi_is_supported(self):
        rng = np.random.default_rng(41907)
        ref = rng.integers(0,256,(305,402,3),dtype=np.uint8)[:,::2]
        ref.flags.writeable = False
        output = rng.random((305,402,3),dtype=np.float32)[:,::2]
        expected = previous(output,ref,[.03,.05,.93,.95],.19)
        protect_reference(output,ref,[.03,.05,.93,.95],.19)
        np.testing.assert_array_equal(output,expected)

    def test_subpixel_roi_error_does_not_modify_pixels(self):
        ref = np.full((3,3,3),81,np.uint8)
        output = np.full(ref.shape,.37,np.float32)
        before = output.copy()
        with self.assertRaisesRegex(ValueError,'分辨率'):
            protect_reference(output,ref,[.1,.1,.2,.2],.1)
        np.testing.assert_array_equal(output,before)

    def test_composer_smooth_clean_and_alignment_match_baseline_and_preserve_originals(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Library(Path(tmp)/'data')
            try:
                import cv2
                base = scene(41911,(385,259))
                for i in range(5):
                    frame = cv2.warpAffine(base,np.float32([[1,0,i*.3],[0,1,-i*.2]]),(385,259))
                    frame[95:119,30+i*53:49+i*53] = [240,12,35]
                    path = lib.root/'inbox'/f'generated-{i}.png'
                    Image.fromarray(frame).save(path)
                    lib.enqueue(path,path.name,'generated protection fixture')
                lib.pending.join()
                assets = lib.rows('SELECT * FROM assets ORDER BY rowid')
                hashes = [digest(a['path']) for a in assets]
                composer = Composer(lib)
                def old_in_place(output,ref,roi,feather):
                    output[:] = previous(output,ref,roi,feather)
                    return output
                def render(implementation,options):
                    with patch('imaging.protect_reference',implementation):
                        jid = composer.submit(dict(ids=[a['id'] for a in assets],mode='long',format='png',protect_roi=[.25,.15,.75,.85],**options))
                        deadline = time.monotonic()+30
                        while time.monotonic()<deadline:
                            row = lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                            if row['status'] in ('done','error') and not composer.busy.locked():
                                break
                            time.sleep(.01)
                        self.assertEqual(row['status'],'done',row['error'])
                    with Image.open(row['output']) as im:
                        pixels = np.array(im)
                    recipe = json.loads(Path(row['output']).with_suffix('.json').read_text())
                    return pixels,recipe
                for options in (dict(fusion='smooth',align=False,feather=0),
                                dict(fusion='clean',align=False,feather=.13,shadow_cleanup=True),
                                dict(fusion='smooth',align=True,feather=.13)):
                    with self.subTest(options=options):
                        before,old = render(old_in_place,options)
                        after,new = render(protect_reference,options)
                        np.testing.assert_array_equal(after,before)
                        for key in ('fusion_report','protect_roi','feather','alignment','transforms','coverage_min','coverage_max'):
                            self.assertEqual(new[key],old[key])
                        mask = region_mask(259,385,new['protect_roi'],new['feather'])
                        np.testing.assert_array_equal(after[mask==1],base[mask==1])
                self.assertEqual(hashes,[digest(a['path']) for a in assets])
                self.assertFalse(list((lib.root/'exports').glob('.stack-*')))
            finally:
                lib.close()

if __name__ == '__main__':
    unittest.main()
