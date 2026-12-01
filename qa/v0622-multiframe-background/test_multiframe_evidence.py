"""Different causal controls, plus the exact missing-leg subtraction defect."""
from pathlib import Path
import sys,json,unittest
import cv2,numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path.insert(0,str(W/'qa/v0621-thin-structures'))
from native_temporal import fuse
from background_evidence import linear,luma,classify_stack,completion_only,exposure_stable
cv2.setNumThreads(1)

class BackgroundEvidence(unittest.TestCase):
    def scene(self):
        rng=np.random.default_rng(62201);gray=rng.integers(100,210,(96,128),dtype=np.uint8)
        return np.repeat(gray[...,None],3,axis=-1)
    def classify(self,current,refs,valid=None):
        valid=np.ones(refs.shape[:3],bool) if valid is None else valid
        exposure=[exposure_stable(current,r,v) for r,v in zip(refs,valid)]
        return classify_stack(current,refs,valid,np.zeros_like(valid),exposure_ok=exposure)
    def test_first_red_selected_one_pixel_leg_must_not_be_subtracted(self):
        semantic=np.zeros((20,20),bool);semantic[3:17,10]=True
        forward=np.full(semantic.shape,1,np.uint8);reverse=np.full(semantic.shape,4,np.uint8)
        before,_=fuse(semantic,forward,reverse);self.assertFalse(before.any())
        e={'foreground_motion_views':np.zeros(semantic.shape,np.uint8),'static_dark':np.ones(semantic.shape,bool)}
        after,_=completion_only(semantic,before,e);self.assertTrue(np.array_equal(after,semantic))
    def test_three_other_actual_exposed_texture_views_accept_shadow_interior(self):
        ref=self.scene();im=linear(ref);im[32:64,40:88]*=.6
        current=np.rint(np.where(im<=.0031308,im*12.92,1.055*np.maximum(im,0)**(1/2.4)-.055)*255).clip(0,255).astype(np.uint8)
        e=self.classify(current,np.stack([ref,ref.copy(),ref.copy()]));self.assertTrue(e['shadow'][40:56,48:80].all())
    def test_same_static_dark_texture_never_becomes_cast_shadow(self):
        current=self.scene();current[32:64,40:88]//=2;e=self.classify(current,np.stack([current.copy()]*3))
        self.assertFalse(e['shadow'].any());self.assertTrue(e['static_dark'][40:56,48:80].all())
    def test_independent_dynamic_reflection_phases_not_static_shadow(self):
        current=self.scene();rng=np.random.default_rng(62202);refs=rng.integers(50,240,(6,*current.shape),dtype=np.uint8)
        e=self.classify(current,refs);self.assertFalse(e['shadow'].any())
    def test_global_exposure_drop_does_not_become_local_shadow(self):
        ref=self.scene();current=(ref.astype(np.float32)*.65).astype(np.uint8);e=self.classify(current,np.stack([ref.copy()]*3))
        self.assertFalse(e['shadow'].any())
    def test_two_visible_views_still_unknown(self):
        ref=self.scene();e=self.classify(ref,np.stack([ref.copy()]*2));self.assertFalse(e['shadow'].any());self.assertFalse(e['static_dark'].any())
    def test_foreground_obscured_references_not_three_background_views(self):
        ref=self.scene();refs=np.stack([ref]*3);valid=np.ones(refs.shape[:3],bool);fg=np.ones_like(valid)
        e=classify_stack(ref,refs,valid,fg,exposure_ok=[True]*3);self.assertFalse(e['shadow'].any());self.assertFalse(e['static_dark'].any())
    def test_unknown_new_foreground_not_auto_accepted(self):
        semantic=np.zeros((10,10),bool);candidate=np.ones_like(semantic);e={'foreground_motion_views':np.full(semantic.shape,2,np.uint8),'static_dark':np.zeros_like(semantic)}
        result,_=completion_only(semantic,candidate,e);self.assertFalse(result.any())
    def test_camera_static_background_vetoes_false_thin_addition(self):
        semantic=np.zeros((10,10),bool);candidate=np.ones_like(semantic);e={'foreground_motion_views':np.full(semantic.shape,3,np.uint8),'static_dark':np.ones_like(semantic)}
        result,_=completion_only(semantic,candidate,e);self.assertFalse(result.any())
    def test_new_subject_supported_by_three_moving_views_is_retained(self):
        semantic=np.zeros((10,10),bool);candidate=np.zeros_like(semantic);candidate[:,4]=True
        e={'foreground_motion_views':np.full(semantic.shape,3,np.uint8),'static_dark':np.zeros_like(semantic)}
        result,_=completion_only(semantic,candidate,e);self.assertTrue(np.array_equal(result,candidate))

if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(BackgroundEvidence));p=Q/'generated-controls-first.json';assert not p.exists()
    p.write_text(json.dumps({'run':r.testsRun,'failures':len(r.failures),'errors':len(r.errors),'generated_not_real_effect':True},indent=2)+'\n')
    raise SystemExit(0 if r.wasSuccessful() else 2)
