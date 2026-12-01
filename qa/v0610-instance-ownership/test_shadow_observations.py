from pathlib import Path
import sys,unittest
import numpy as np
W=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(W/'qa/v0606-instance-surface'),str(W/'qa/v0609-surface-consensus'),str(W/'qa/v0604-temporal-completion')]
from shadow_observations import observed_illumination
from shadow_motion import illumination_motion
from shadow_field import qualify_shadow_field

class ShadowObservationTests(unittest.TestCase):
    def fixture(self):
        y,x=np.mgrid[:36,:48];rng=np.random.default_rng(610)
        background=rng.uniform(.2,.6,(36,48,3)).astype(np.float32)
        alpha=.55*np.exp(-((x-19)**2+(y-17)**2)/18)
        next_alpha=.55*np.exp(-((x-22)**2+(y-17)**2)/18)
        p=np.stack([background,background,background,background*(1-alpha[...,None]),background*(1-next_alpha[...,None])])
        visible=np.ones(p.shape[:3],bool);visible[3]=alpha<.01;visible[4]=next_alpha<.01
        return p,visible,np.zeros_like(visible),alpha>.12

    def test_shaded_ground_is_measurement_not_clear_background(self):
        p,v,o,c=self.fixture();fields,measured,b=observed_illumination(p,v,o)
        self.assertTrue(measured[3][c].all());self.assertFalse(v[3][c].any())
        np.testing.assert_allclose(b,p[0],atol=1e-6)

    def test_legacy_conflated_validity_rejects_real_moving_shadow(self):
        p,v,o,c=self.fixture();f,m,_=observed_illumination(p,v,o)
        self.assertFalse(illumination_motion(f[3],f[4],c,[3,0],v[3],v[4])[0])
        self.assertTrue(illumination_motion(f[3],f[4],c,[3,0],m[3],m[4])[0])

    def test_actual_opaque_core_is_not_ground_measurement(self):
        p,v,o,c=self.fixture();o[3][c]=True
        self.assertFalse(observed_illumination(p,v,o)[1][3][c].any())

    def test_insufficient_clear_views_never_invent_ground(self):
        p,v,o,c=self.fixture();v[:3]=False
        self.assertFalse(observed_illumination(p,v,o)[1].any())

    def test_dark_cloth_cannot_replace_the_whole_texture_check(self):
        p,v,o,c=self.fixture();cloth=p[0].copy();cloth[c]=.06
        self.assertFalse(qualify_shadow_field(cloth,p[:3],c)[0])

    def test_original_pixels_unchanged(self):
        p,v,o,c=self.fixture();saved=p.copy();observed_illumination(p,v,o);np.testing.assert_array_equal(p,saved)

if __name__=='__main__':unittest.main()
