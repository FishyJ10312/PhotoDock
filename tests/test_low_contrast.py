import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'/'baselines'))
import cv2
import numpy as np
from PIL import Image
from core import Library,digest
from imaging import Composer
from stacking import estimate_alignment
from alignment_baseline_v042 import estimate_alignment as previous
from check_low_contrast_v043 import pair,negatives
from reproduce_long_v04 import scene,endpoint_error


class LowContrastTests(unittest.TestCase):
    def test_faint_background_with_noise_and_excluded_foreground(self):
        for seed in (3701,3719,3733):
            for occlusion in (False,True):
                with self.subTest(seed=seed,occlusion=occlusion):
                    a,b,truth,roi=pair(seed,.15,occlusion)
                    before=(a.copy(),b.copy())
                    with self.assertRaises(ValueError):previous(a,b,roi)
                    matrix,report=estimate_alignment(a,b,roi)
                    self.assertLess(endpoint_error(matrix,truth,a.shape),.5)
                    self.assertTrue(report['low_contrast_retry'])
                    self.assertEqual(report['feature_contrast_threshold'],.008)
                    np.testing.assert_array_equal(a,before[0]);np.testing.assert_array_equal(b,before[1])

    def test_insufficient_or_unrelated_background_still_rejected(self):
        for name,a,b,roi in negatives():
            with self.subTest(case=name):
                with self.assertRaises(ValueError):estimate_alignment(a,b,roi)

    def test_normal_contrast_keeps_previously_validated_fit(self):
        a=scene(3803)
        transform=cv2.getRotationMatrix2D((320,240),.9,1.002)
        transform[:,2]+=[3.5,-2.2]
        b=cv2.warpAffine(a,transform,(640,480))
        old,_=previous(a,b)
        matrix,report=estimate_alignment(a,b)
        np.testing.assert_allclose(matrix,old,rtol=0,atol=1e-10)
        self.assertFalse(report['low_contrast_retry'])
        self.assertEqual(report['feature_contrast_threshold'],.025)

    def test_composer_exports_fallback_diagnostics_and_preserves_originals(self):
        a,b,truth,roi=pair(3821,.15,True)
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'data')
            try:
                for i,frame in enumerate((a,b)):
                    p=lib.root/'inbox'/f'low-{i}.png';Image.fromarray(frame).save(p)
                    lib.enqueue(p,p.name,'generated low contrast fixture')
                lib.pending.join()
                assets=lib.rows('SELECT * FROM assets ORDER BY rowid')
                before=[digest(a['path']) for a in assets]
                comp=Composer(lib)
                jid=comp.submit({'ids':[a['id'] for a in assets],'mode':'long','align':True,'format':'png','protect_roi':roi,'feather':0})
                deadline=time.monotonic()+10
                while time.monotonic()<deadline:
                    job=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                    if job['status'] in ('done','error') and not comp.busy.locked():break
                    time.sleep(.02)
                self.assertEqual(job['status'],'done',job['error'])
                recipe=json.loads(Path(job['output']).with_suffix('.json').read_text())
                self.assertTrue(recipe['alignment'][1]['low_contrast_retry'])
                self.assertTrue(recipe['alignment'][1]['excluded_subject'])
                self.assertLess(endpoint_error(recipe['transforms'][1],truth,a.shape),.5)
                with Image.open(job['output']) as image:
                    np.testing.assert_array_equal(np.array(image)[150:290,200:400],a[150:290,200:400])
                self.assertEqual([digest(a['path']) for a in assets],before)
            finally:lib.close()
