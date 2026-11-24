"""Global-shear recovery and independent-motion controls, with known ground truth."""
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import cv2
import numpy as np
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'/'baselines')]
from stacking import estimate_alignment,validated_affine
from stacking_baseline_v0419 import estimate_alignment as previous
from reproduce_long_v04 import scene,endpoint_error
from check_affine_quality_v0420 import sequence,render,quality
from core import Library,digest
from imaging import Composer


class AffineRefinementTests(unittest.TestCase):
    def test_held_out_shear_seeds_recover_edges_without_relaxing_old_gates(self):
        for seed in (42203,42221):
            ref=scene(seed,(960,640))
            for shear in (-.01,.008):
                matrix=np.float64([[1,shear,3],[0,1,-2]])
                matrix[:,2]-=(matrix[:,:2]-np.eye(2))@np.array([480,320])
                other=cv2.warpAffine(ref,matrix,(960,640));expected=cv2.invertAffineTransform(matrix)
                old,_=previous(ref,other);new,report=estimate_alignment(ref,other)
                self.assertGreater(endpoint_error(old,expected,ref.shape),1.)
                self.assertLess(endpoint_error(new,expected,ref.shape),.15)
                self.assertTrue(report['affine_refined'])
                self.assertLess(report['affine_validation']['holdout_after_px'],.35)

    def test_fixed_similarity_outputs_remain_bit_exact(self):
        ref=scene(42239,(810,610))
        for angle,scale in ((0,1),(.8,1.002)):
            matrix=cv2.getRotationMatrix2D((405,305),angle,scale);matrix[:,2]+=[3.4,-2.7]
            other=cv2.warpAffine(ref,matrix,(810,610))
            old,report=previous(ref,other);new,actual=estimate_alignment(ref,other)
            np.testing.assert_array_equal(new,old);self.assertEqual(actual,report)

    def test_spatial_holdout_rejects_disagreement_and_excessive_shape_change(self):
        rng=np.random.default_rng(42241)
        p=rng.uniform([10,10],[950,630],(320,2)).astype(np.float32)
        similarity=np.float64([[1,0,0],[0,1,0]])
        primary=np.ones(len(p),bool)
        small=np.float64([[1,.01,-3.2],[0,1,0]])
        q=cv2.transform(p[None],small)[0]
        candidate,_=validated_affine(p,q,primary,similarity,(960,640))
        self.assertIsNotNone(candidate)
        # Structured incompatible held-out cell motion cannot be fit away.
        cells=np.clip((q/[960,640]*4).astype(int),0,3)
        conflict=q.copy();conflict[cells.sum(1)%2==1,0]+=4
        self.assertIsNone(validated_affine(p,conflict,primary,similarity,(960,640))[0])
        large=np.float64([[1.06,.01,-30],[0,.98,6]])
        self.assertIsNone(validated_affine(p,cv2.transform(p[None],large)[0],primary,similarity,(960,640))[0])
        self.assertIsNone(validated_affine(p[:20],q[:20],primary[:20],similarity,(960,640))[0])
        with patch('cv2.estimateAffine2D',side_effect=cv2.error('injected')):
            self.assertIsNone(validated_affine(p,q,primary,similarity,(960,640))[0])

    def test_error_recovery_keeps_previously_valid_similarity(self):
        ref=scene(42251,(960,640));m=np.float64([[1,.008,0],[0,1,0]])
        other=cv2.warpAffine(ref,m,(960,640));old,report=previous(ref,other)
        with patch('cv2.estimateAffine2D',side_effect=cv2.error('injected')):
            actual,diagnostics=estimate_alignment(ref,other)
        np.testing.assert_array_equal(old,actual);self.assertEqual(report,diagnostics)

    def test_sequence_improves_static_details_and_transient_region_without_sharpening(self):
        truth,frames,expected=sequence(42257)
        for fusion in ('smooth','clean'):
            before,_=render(frames,previous,fusion);after,_=render(frames,estimate_alignment,fusion)
            old=quality(before,truth);new=quality(after,truth)
            self.assertLess(new['static_rmse_srgb_codes'],old['static_rmse_srgb_codes']*.7)
            self.assertLess(new['detail_rmse_srgb_codes'],old['detail_rmse_srgb_codes'])
            # Interpolation already imposes a quality floor. Compare to the
            # exact known transforms, not a percentage inferred from one demo.
            matrices=iter(expected[1:])
            def oracle(*args,**kwargs):return next(matrices),{'method':'known generated transform'}
            ideal,_=render(frames,oracle,fusion)
            self.assertLess(float(np.abs(after.astype(np.float32)-ideal).mean()),.6)
            if fusion=='clean':
                self.assertLess(new['transient_band_mae_srgb_codes'],old['transient_band_mae_srgb_codes']*.8)
            else:
                # User-selected trail mode retains red motion observations.
                self.assertGreater(new['transient_band_mae_srgb_codes'],2.5)

    def test_composer_diagnostics_protection_inputs_and_cleanup(self):
        _,frames,_=sequence(42271)
        with tempfile.TemporaryDirectory() as tmp:
            lib=Library(Path(tmp)/'data')
            try:
                for i,frame in enumerate(frames):
                    path=lib.root/'inbox'/f'generated-{i}.png';Image.fromarray(frame).save(path);lib.enqueue(path,path.name,'generated affine fixture')
                lib.pending.join();assets=lib.rows('SELECT * FROM assets ORDER BY rowid')
                hashes=[digest(a['path']) for a in assets];composer=Composer(lib)
                jid=composer.submit({'ids':[a['id'] for a in assets],'mode':'long','align':True,'fusion':'clean','format':'png','protect_roi':[.28,.26,.42,.44],'feather':0})
                deadline=time.monotonic()+20
                while time.monotonic()<deadline:
                    row=lib.rows('SELECT * FROM jobs WHERE id=?',(jid,))[0]
                    if row['status'] in ('done','error') and not composer.busy.locked():break
                    time.sleep(.02)
                self.assertEqual(row['status'],'done',row['error'])
                report=json.loads(Path(row['output']).with_suffix('.json').read_text())
                self.assertTrue(any(r.get('affine_refined') for r in report['alignment']))
                with Image.open(row['output']) as im:result=np.array(im)
                np.testing.assert_array_equal(result[166:281,268:403],frames[0][166:281,268:403])
                self.assertEqual(hashes,[digest(a['path']) for a in assets])
                self.assertFalse(list((lib.root/'exports').glob('.stack-*')))
            finally:lib.close()

if __name__=='__main__':unittest.main()
