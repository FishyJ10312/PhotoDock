import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parent/'baselines'))
import cv2
import numpy as np
from PIL import Image
from imaging import Composer, align_to, linear, encode
from stacking import TemporalStack
from core import Library, digest
from reproduce_long_v04 import scene, endpoint_error


class AlignmentQualityTests(unittest.TestCase):
    def test_held_out_rotation_noise_and_exposure(self):
        for seed in (1301,1409,1523):
            with self.subTest(seed=seed):
                a=scene(seed,(810,610))
                mat=cv2.getRotationMatrix2D((405,305),1.1,1.003)
                mat[:,2]+=[-6.35,4.6]
                b=cv2.warpAffine(a,mat,(810,610))
                noise=np.random.default_rng(seed).normal(0,1.2,b.shape)
                b=np.clip(b*.87+noise,0,255).astype(np.uint8)
                _,_,found=align_to(a,b)
                self.assertLess(endpoint_error(found,cv2.invertAffineTransform(mat),a.shape),.5)

    def test_moving_foreground_excluded_from_background_fit(self):
        a=scene(1601);background=a.copy()
        patch=np.random.default_rng(17).integers(0,256,(240,330,3),dtype=np.uint8)
        a[110:350,150:480]=patch
        mat=np.float32([[1,0,3.3],[0,1,-2.4]])
        b=cv2.warpAffine(background,mat,(640,480));b[121:361,131:461]=patch
        report={}
        _,_,found=align_to(a,b,exclude_roi=[.19,.20,.77,.79],diagnostics=report)
        self.assertLess(endpoint_error(found,cv2.invertAffineTransform(mat),a.shape),.5)
        self.assertTrue(report['excluded_subject'])

    def test_local_feature_cluster_is_rejected(self):
        a=np.full((480,640,3),120,np.uint8)
        a[200:280,280:360]=np.random.default_rng(4).integers(0,256,(80,80,3),dtype=np.uint8)
        with self.assertRaisesRegex(ValueError,'局部|匹配'):
            align_to(a,a)

    def test_large_exclusion_flat_unrelated_and_large_view_change_fail(self):
        a=scene(1723)
        for b,roi in [(a,[0,0,1,1]),(scene(1823),None),(np.full_like(a,127),None),
                      (cv2.warpAffine(a,np.float32([[1,0,150],[0,1,0]]),(640,480)),None)]:
            with self.subTest(roi=roi):
                with self.assertRaises(ValueError): align_to(a,b,exclude_roi=roi)

    def test_linear_warp_preserves_half_pixel_light_energy(self):
        a=np.zeros((40,50,3),np.uint8);a[:,25:]=255
        mat=np.float64([[1,0,.5],[0,1,0]])
        with patch('stacking.estimate_alignment',return_value=(mat,{})):
            result,valid,_=align_to(a,a,linear_output=True)
        self.assertAlmostEqual(float(result[20,25,0]),.5)
        self.assertEqual(int(encode(result)[20,25,0]),188)
        self.assertFalse(valid[:,0].any())

    def test_refinement_failure_keeps_validated_transform(self):
        a=scene(1931);mat=np.float32([[1,0,4],[0,1,-3]])
        b=cv2.warpAffine(a,mat,(640,480))
        with patch('cv2.findTransformECC',side_effect=cv2.error('injected ECC failure')):
            _,_,found=align_to(a,b)
        self.assertLess(endpoint_error(found,cv2.invertAffineTransform(mat),a.shape),.5)


class FusionQualityTests(unittest.TestCase):
    def test_transients_reference_ghost_noise_and_invalid_edges(self):
        rng=np.random.default_rng(2129)
        truth=np.full((96,128,3),.25,np.float32)
        frames=[np.clip(truth+rng.normal(0,.003,truth.shape),0,1).astype(np.float32) for _ in range(7)]
        for i,frame in enumerate(frames): frame[35:55,5+i*16:17+i*16]=[.9,.02,.1]
        with tempfile.TemporaryDirectory() as parent:
            stack=TemporalStack(parent,7,truth.shape)
            try:
                for i,f in enumerate(frames):
                    valid=np.ones(truth.shape[:2],bool)
                    if i: valid[:,:3]=False
                    stack.add(i,f,valid)
                clean,report=stack.finish()
                self.assertTrue(np.isfinite(clean).all())
                self.assertLess(np.mean((clean[:,4:]-truth[:,4:])**2),np.mean((np.mean(frames,axis=0)[:,4:]-truth[:,4:])**2)*.05)
                np.testing.assert_allclose(clean[:,:3],frames[0][:,:3],atol=.0002)
                self.assertGreater(report['rejected_fraction'],0)
            finally: stack.close()
            self.assertEqual(list(Path(parent).iterdir()),[])

    def test_static_noise_reduction_and_no_color_drift(self):
        truth=np.full((40,60,3),[.1,.3,.6],np.float32)
        rng=np.random.default_rng(2131)
        frames=[(truth+rng.normal(0,.003,truth.shape)).astype(np.float32) for _ in range(9)]
        with tempfile.TemporaryDirectory() as parent:
            stack=TemporalStack(parent,9,truth.shape)
            try:
                for i,f in enumerate(frames):stack.add(i,f,np.ones(truth.shape[:2],bool))
                clean,_=stack.finish()
                self.assertLess(np.mean((clean-truth)**2),np.mean((frames[0]-truth)**2)*.25)
                np.testing.assert_allclose(clean.mean(axis=(0,1)),truth[0,0],atol=.0003)
            finally:stack.close()

    def test_scratch_disk_capacity_failure_is_explicit(self):
        with tempfile.TemporaryDirectory() as parent:
            with patch('stacking.shutil.disk_usage') as usage:
                usage.return_value.free=0
                with self.assertRaisesRegex(ValueError,'临时空间'):
                    TemporalStack(parent,30,(4000,4000,3))
            self.assertEqual(list(Path(parent).iterdir()),[])


class ComposerV04Tests(unittest.TestCase):
    def test_clean_job_recipe_protection_and_failure_cleanup(self):
        with tempfile.TemporaryDirectory() as parent:
            lib=Library(Path(parent)/'data')
            try:
                for i in range(5):
                    a=np.full((120,160,3),120,np.uint8);a[40:60,5+i*28:22+i*28]=[240,20,20]
                    p=lib.root/'inbox'/f'{i}.png';Image.fromarray(a).save(p);lib.enqueue(p,p.name,'fixture')
                lib.pending.join()
                assets=lib.rows('SELECT * FROM assets ORDER BY rowid');ids=[a['id'] for a in assets]
                before=[digest(a['path']) for a in assets];comp=Composer(lib)
                for extra in [{'fusion':'bad'},{'fusion':'clean','ids':ids[:4]},{'mode':'portrait','fusion':'clean','ids':ids[:2],'roi':[.1,.1,.5,.5]}]:
                    with self.assertRaises(ValueError): comp.submit(dict({'ids':ids},**extra))
                def render():
                    jid=comp.submit({'ids':ids,'mode':'long','align':False,'fusion':'clean','format':'png','protect_roi':[.025,.25,.18,.6],'feather':0})
                    end=time.monotonic()+8
                    while time.monotonic()<end:
                        row=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                        if row['status'] in ('done','error') and not comp.busy.locked(): return row
                        time.sleep(.02)
                    self.fail('Job did not finish')
                row=render();self.assertEqual(row['status'],'done',row['error'])
                image=np.array(Image.open(row['output']));self.assertEqual(tuple(image[50,10]),(240,20,20))
                self.assertEqual(tuple(image[50,40]),(120,120,120))
                recipe=json.loads(Path(row['output']).with_suffix('.json').read_text())
                self.assertEqual(recipe['fusion'],'clean');self.assertEqual(recipe['working_bits'],32)
                self.assertEqual(len(recipe['alignment']),5)
                with patch('stacking.np.save',side_effect=OSError('injected disk full')):
                    failed=render()
                self.assertEqual(failed['status'],'error');self.assertIn('disk full',failed['error'])
                self.assertEqual(list((lib.root/'exports').glob('.stack-*')),[])
                self.assertEqual([digest(a['path']) for a in assets],before)
                self.assertFalse(comp.busy.locked())
            finally:lib.close()
