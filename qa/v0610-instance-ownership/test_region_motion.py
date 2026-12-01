import unittest
import numpy as np
from region_motion import fit_observed_affine,verify_region,transform

class RegionMotionTests(unittest.TestCase):
    def test_observed_affine_reconstructs_all_independent_blocks(self):
        y,x=np.mgrid[3:19,3:19];p=np.c_[x.ravel(),y.ravel()];q=p+[2,1]
        model,r=fit_observed_affine(p,q);self.assertIsNotNone(model);np.testing.assert_allclose(transform(p,model),q,atol=1e-6)

    def test_disjoint_spatial_disagreement_rejected(self):
        y,x=np.mgrid[3:19,3:19];p=np.c_[x.ravel(),y.ravel()];q=p.astype(float)+[2,1];q[((p[:,0]//4+p[:,1]//4)%2)==1]+=10
        self.assertIsNone(fit_observed_affine(p,q)[0])

    def fixture(self):
        rng=np.random.default_rng(610);current=rng.integers(40,200,(30,40,3),dtype=np.uint8);following=np.zeros_like(current);following[:,2:]=current[:,:-2]
        y,x=np.mgrid[5:23,5:28];anchors=np.c_[x.ravel(),y.ravel()];y,x=np.mgrid[12:17,16:21];component=np.c_[x.ravel(),y.ravel()];f=np.zeros((30,40,2),np.float32);f[...,0]=2
        return [current,following,component,anchors,f,-f,np.ones((30,40),bool),np.ones((30,40),bool)]

    def test_complete_boundary_matches_actor_context(self):self.assertTrue(verify_region(*self.fixture())[0])

    def test_semantics_alone_do_not_clear_stationary_background(self):
        args=self.fixture();args[1]=args[0].copy();self.assertFalse(verify_region(*args)[0])

    def test_no_original_foreground_correspondence_no_extrapolation(self):
        args=self.fixture();args[-2][:]=False;self.assertFalse(verify_region(*args)[0])

if __name__=='__main__':unittest.main()
