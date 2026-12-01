"""Known generated planes and independent rejection controls; no hardware."""
import hashlib
import json
from pathlib import Path
import sys
import subprocess
import unittest
from unittest.mock import patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import native_alignment as native


def generated(seed=44681):
    rng = np.random.default_rng(seed)
    noise = cv2.GaussianBlur(rng.normal(0, 1, (1200, 1600)).astype(np.float32), (0, 0), .8)
    coarse = cv2.resize(rng.uniform(-1, 1, (80, 100)).astype(np.float32), (1600, 1200), interpolation=cv2.INTER_CUBIC)
    gray = np.clip(135+noise*40+coarse*25, 30, 225).astype(np.uint8)
    return np.repeat(gray[:, :, None], 3, axis=2)


class NativeAlignmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = generated()
        cls.roi = [.1, .15, .5, .7]
        cls.base = np.float64([[1, 0, 0], [0, 1, 0]])
        cls.bounds = native.detail_bounds(cls.ref.shape, cls.roi)

    def image(self, delta):
        other = self.ref.copy()
        matrix = self.base.copy()
        matrix[:, 2] += delta
        shifted = cv2.warpAffine(self.ref, matrix, (1600, 1200))
        x1, y1, x2, y2 = self.bounds
        other[y1-64:y2+64, x1-64:x2+64] = shifted[y1-64:y2+64, x1-64:x2+64]
        return other

    def test_known_translated_near_plane_improves_actual_rgb_with_bounded_shape(self):
        for delta in ((.55, -.4), (5.25, -2.5), (18, -4)):
            other = self.image(delta)
            before = hashlib.sha256(self.ref.tobytes()+other.tobytes()+self.base.tobytes()).hexdigest()
            actual, report = native.estimate_detail_alignment(self.ref, other, self.base, self.roi)
            self.assertTrue(report['accepted'], report)
            self.assertLess(np.abs(actual[:, :2]-self.base[:, :2]).max(), .0005)
            self.assertLess(np.linalg.norm(actual[:, 2]+delta), .15)
            old = cv2.warpAffine(other, self.base, (1600, 1200)).astype(np.float32)
            new = cv2.warpAffine(other, actual, (1600, 1200)).astype(np.float32)
            x1, y1, x2, y2 = self.bounds
            target = self.ref[y1+40:y2-40, x1+40:x2-40].astype(np.float32)
            self.assertLess(float(np.mean((new[y1+40:y2-40,x1+40:x2-40]-target)**2)),
                            float(np.mean((old[y1+40:y2-40,x1+40:x2-40]-target)**2))*.7)
            self.assertEqual(report['phase_calls'], 1)
            self.assertLessEqual(report['ecc_calls'], 12)
            self.assertEqual(before, hashlib.sha256(self.ref.tobytes()+other.tobytes()+self.base.tobytes()).hexdigest())

    def test_opt_out_returns_original_object_without_any_cv_inference(self):
        with patch('native_alignment.cv2.phaseCorrelate', side_effect=AssertionError('phase called')):
            with patch('native_alignment.cv2.findTransformECC', side_effect=AssertionError('ecc called')):
                actual, report = native.estimate_detail_alignment(self.ref, self.ref, self.base, None)
        self.assertIs(actual, self.base)
        self.assertIsNone(report)

    def test_correct_global_transform_is_retained_exactly(self):
        actual, report = native.estimate_detail_alignment(self.ref, self.ref.copy(), self.base, self.roi)
        self.assertIs(actual, self.base)
        self.assertEqual(report['reason'], 'already_aligned')

    def test_invalid_or_overlarge_roi_is_rejected(self):
        for roi in ([0, 0, 1, 1], [-.1, .1, .2, .2], [.2, .2, .1, .4],
                    [.1, .1, float('nan'), .3], [True, .1, .4, .4], 'oops', [], False):
            with self.subTest(roi=roi):
                with self.assertRaises(ValueError):
                    native.estimate_detail_alignment(self.ref, self.ref, self.base, roi)

    def test_too_small_flat_and_one_direction_periodic_windows_do_not_fit(self):
        stripes = np.repeat((128+40*np.sin(np.arange(1600)/3))[None, :], 1200, axis=0).astype(np.uint8)
        stripes = np.repeat(stripes[:, :, None], 3, axis=2)
        for ref, roi in ((self.ref, [.1, .1, .2, .2]), (np.full_like(self.ref, 127), self.roi), (stripes, self.roi)):
            with patch('native_alignment.cv2.findTransformECC', side_effect=AssertionError('ecc called')):
                actual, report = native.estimate_detail_alignment(ref, ref, self.base, roi)
            self.assertIs(actual, self.base)
            self.assertFalse(report['attempted'])

    def test_high_match_over_limit_is_not_dropped_to_select_remaining_plane(self):
        other = self.image((.55, -.4))
        with patch('native_alignment.cv2.findTransformECC', return_value=(.99, np.float32([[1,0,33],[0,1,0]]))):
            actual, report = native.estimate_detail_alignment(self.ref, other, self.base, self.roi)
        self.assertIs(actual, self.base)
        self.assertEqual(report['reason'], 'native_correction_exceeds_limit')
        self.assertEqual(report['ecc_calls'], 1)

    def test_real_two_plane_disagreement_keeps_old_matrix(self):
        other = self.ref.copy()
        x1, y1, x2, y2 = self.bounds
        plus = cv2.warpAffine(self.ref, np.float64([[1,0,1],[0,1,0]]), (1600,1200))
        minus = cv2.warpAffine(self.ref, np.float64([[1,0,-1],[0,1,0]]), (1600,1200))
        for row in range(4):
            for col in range(4):
                xa=x1+round(col*(x2-x1)/4);xb=x1+round((col+1)*(x2-x1)/4)
                ya=y1+round(row*(y2-y1)/4);yb=y1+round((row+1)*(y2-y1)/4)
                other[ya:yb,xa:xb]=(plus if (row+col)%2==0 else minus)[ya:yb,xa:xb]
        actual, report = native.estimate_detail_alignment(self.ref, other, self.base, self.roi)
        self.assertIs(actual, self.base)
        self.assertEqual(report['reason'], 'conflicting_native_motion')

    def test_train_improvement_cannot_hide_opposite_heldout_even_if_fit_claims_consensus(self):
        other = self.ref.copy()
        pool, size = native._tiles(self.ref, self.bounds)
        plus = cv2.warpAffine(self.ref, np.float64([[1,0,1],[0,1,0]]), (1600,1200))
        minus = cv2.warpAffine(self.ref, np.float64([[1,0,-1],[0,1,0]]), (1600,1200))
        for tile in pool:
            x,y=tile['x'],tile['y']
            other[y:y+size,x:x+size]=(plus if (tile['row']+tile['col'])%2==0 else minus)[y:y+size,x:x+size]
        # This software control deliberately makes the fitter report identical
        # shifts. Acceptance still measures held-out raw samples independently.
        def fake_fit(*args):
            matrix=np.float32([[1,0,1],[0,1,0]]) if args[3]==cv2.MOTION_AFFINE else np.eye(2,3,dtype=np.float32)
            return .99,matrix
        with patch('native_alignment.cv2.findTransformECC', side_effect=fake_fit):
            actual, report = native.estimate_detail_alignment(self.ref, other, self.base, self.roi)
        self.assertIs(actual, self.base)
        self.assertEqual(report['reason'], 'holdout_did_not_improve')
        self.assertTrue(any(s['raw_after'] > s['raw_before'] for s in report['holdout']))

    def test_failed_or_nonfinite_phase_and_ecc_keep_exact_matrix_and_json_finite(self):
        other = self.image((.55, -.4))
        controls = [patch('native_alignment.cv2.phaseCorrelate', side_effect=cv2.error('phase failed')),
                    patch('native_alignment.cv2.phaseCorrelate', return_value=((float('nan'),0),float('nan'))),
                    patch('native_alignment.cv2.findTransformECC', side_effect=cv2.error('ecc failed')),
                    patch('native_alignment.cv2.findTransformECC', return_value=(.99,np.float32([[1,0,np.nan],[0,1,0]])))]
        for control in controls:
            with control:
                actual, report = native.estimate_detail_alignment(self.ref, other, self.base, self.roi)
            self.assertIs(actual, self.base)
            self.assertFalse(report['accepted'])
            json.dumps(report, allow_nan=False)

    def test_target_exposure_gain_does_not_create_a_new_translation(self):
        other=np.clip(self.ref.astype(np.float32)*1.1+8,0,255).astype(np.uint8)
        actual, report=native.estimate_detail_alignment(self.ref,other,self.base,self.roi)
        self.assertIs(actual,self.base)
        self.assertFalse(report['accepted'])

    def test_source_defocus_is_not_reported_as_restored_detail(self):
        other=cv2.GaussianBlur(self.ref,(0,0),2.)
        actual,report=native.estimate_detail_alignment(self.ref,other,self.base,self.roi)
        self.assertIs(actual,self.base)
        self.assertFalse(report['accepted'])

    def test_known_small_scale_shear_and_rotation_in_near_plane(self):
        x1,y1,x2,y2=self.bounds;center=np.array([(x1+x2)/2,(y1+y2)/2])
        for sx,sy,shear,angle in ((.012,-.004,.008,0),(.003,.003,0,.8),(.018,0,.006,.3)):
            theta=np.deg2rad(angle)
            a=np.array([[np.cos(theta),-np.sin(theta)],[np.sin(theta),np.cos(theta)]])@np.array([[1+sx,shear],[0,1+sy]])
            forward=np.column_stack([a,center-a@center+[5,-2]])
            shifted=cv2.warpAffine(self.ref,forward,(1600,1200));other=self.ref.copy()
            other[y1-64:y2+64,x1-64:x2+64]=shifted[y1-64:y2+64,x1-64:x2+64]
            actual,report=native.estimate_detail_alignment(self.ref,other,self.base,self.roi)
            self.assertTrue(report['accepted'],report)
            expected=cv2.invertAffineTransform(forward)
            corners=np.float64([[x1+30,y1+30],[x2-31,y1+30],[x1+30,y2-31],[x2-31,y2-31]])[None]
            self.assertLess(float(np.linalg.norm(cv2.transform(corners,actual)-cv2.transform(corners,expected),axis=-1).mean()),.15)
            self.assertLessEqual(report['max_remaining_native_shift_px'],.35)

    def test_excessive_scale_shear_rotation_and_reflection_are_not_fitted_away(self):
        other=self.image((.55,-.4))
        theta=np.deg2rad(2.)
        matrices=[np.float32([[1.04,0,0],[0,1,0]]),np.float32([[1,.08,0],[0,1,0]]),
                  np.float32([[np.cos(theta),-np.sin(theta),0],[np.sin(theta),np.cos(theta),0]]),
                  np.float32([[-1,0,0],[0,1,0]])]
        for matrix in matrices:
            with patch('native_alignment.cv2.findTransformECC',return_value=(.99,matrix)):
                actual,report=native.estimate_detail_alignment(self.ref,other,self.base,self.roi)
            self.assertIs(actual,self.base)
            self.assertEqual(report['reason'],'native_shape_exceeds_limit')

    def test_large_roi_fit_is_bounded_and_native_holdout_remains_independent(self):
        ref=cv2.resize(generated(44873),(3200,2400),interpolation=cv2.INTER_CUBIC)
        roi=[.1,.15,.5,.7];bounds=native.detail_bounds(ref.shape,roi)
        image=cv2.warpAffine(ref,np.float64([[1,0,5.25],[0,1,-2.5]]),(3200,2400))
        actual,report=native.estimate_detail_alignment(ref,image,self.base,roi)
        self.assertTrue(report['accepted'],report)
        self.assertLessEqual(max(report['phase_size']),512)
        self.assertLessEqual(max(report['fit_size']),1024)
        self.assertEqual(report['phase_calls'],1)
        self.assertLessEqual(report['ecc_calls'],7)
        self.assertLessEqual(report['holdout_tiles'],6)
        self.assertLessEqual(report['max_remaining_native_shift_px'],.35)

    def test_empty_coarse_training_support_never_reads_heldout_to_initialize(self):
        other=self.image((.55,-.4))
        views=(np.zeros((64,64),np.float32),np.zeros((64,64),np.float32),
               np.zeros((64,64),np.uint8),np.eye(3), (64,64))
        with patch('native_alignment._fit_views',return_value=views):
            with patch('native_alignment.cv2.phaseCorrelate',side_effect=AssertionError('invalid FFT')):
                actual,report=native.estimate_detail_alignment(self.ref,other,self.base,self.roi)
        self.assertIs(actual,self.base)
        self.assertEqual(report['reason'],'native_phase_failed')

    def test_local_ecc_and_phase_do_not_advance_global_opencv_rng(self):
        # RNG state is not readable/restorable through OpenCV, so this check
        # runs in an isolated interpreter without changing other test fixtures.
        code='''import sys,numpy as np,cv2
from test_native_alignment import generated
from native_alignment import estimate_detail_alignment
ref=generated(44881);im=cv2.warpAffine(ref,np.float64([[1,0,5.25],[0,1,-2.5]]),(1600,1200));m=np.float64([[1,0,0],[0,1,0]])
cv2.setRNGSeed(44881);expected=np.empty((40,40),np.float32);cv2.randu(expected,0,1)
cv2.setRNGSeed(44881);estimate_detail_alignment(ref,im,m,[.1,.15,.5,.7]);actual=np.empty_like(expected);cv2.randu(actual,0,1)
assert np.array_equal(actual,expected)
'''
        result=subprocess.run([sys.executable,'-c',"import sys;sys.path[:0]="+repr([str(ROOT),str(ROOT/'tests')])+";"+code],
                              capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_invalid_matrix_or_media_shape_does_not_enter_fitter(self):
        for matrix,image in ((np.ones((3,3)),self.ref),(np.full((2,3),np.nan),self.ref),
                             (self.base,self.ref[:500]),(self.base,self.ref.astype(np.float32))):
            with patch('native_alignment.cv2.findTransformECC',side_effect=AssertionError('ecc called')):
                actual,report=native.estimate_detail_alignment(self.ref,image,matrix,self.roi)
            self.assertIs(actual,matrix)
            self.assertEqual(report['reason'],'invalid_input')


if __name__ == '__main__':
    unittest.main()
