"""Measured counterexamples: thin rims, colour identity and evidence provenance."""
import unittest,json,hashlib
from pathlib import Path
import cv2,numpy as np
from native_temporal import warp_state,reseed,fuse,reverse_observation
Q=Path(__file__).resolve().parent
cv2.setNumThreads(1)

class NativeEvidence(unittest.TestCase):
    def fields(self,a,b,dx=1.):
        gray=lambda im:cv2.cvtColor(im,cv2.COLOR_RGB2GRAY)
        f=np.zeros((*a.shape[:2],2),np.float32);f[...,0]=dx
        return gray(a),gray(b),f,-f
    def source(self):
        rng=np.random.default_rng(62102);im=rng.integers(40,210,(64,96,3),dtype=np.uint8)
        mask=np.zeros((64,96),np.uint8);cv2.circle(mask,(42,36),17,1,1);mask[12:53,60]=1
        return im,mask.astype(bool)
    def test_one_native_pixel_rim_and_rod_and_open_hole_survive(self):
        a,mask=self.source();b=np.roll(a,1,axis=1);s=np.where(mask,2,1).astype(np.uint8)
        result,_=warp_state(a,b,s,self.fields(a,b));expected=np.roll(s,1,axis=1)
        self.assertTrue(np.array_equal(result[:,1:],expected[:,1:]));self.assertEqual(result[36,43],1)
    def test_rgb_inputs_and_state_are_immutable(self):
        a,m=self.source();b=np.roll(a,1,axis=1);s=np.where(m,2,1).astype(np.uint8);before=[x.copy() for x in (a,b,s)]
        warp_state(a,b,s,self.fields(a,b))
        for x,y in zip((a,b,s),before):self.assertTrue(np.array_equal(x,y))
    def test_equal_gray_different_surface_colour_is_unknown(self):
        a=np.full((32,40,3),[255,0,0],np.uint8);b=np.full_like(a,[0,130,0]);obs=self.fields(a,b,0)
        self.assertTrue(np.array_equal(obs[0],obs[1]));r,_=warp_state(a,b,np.full((32,40),2,np.uint8),obs)
        self.assertFalse(r.any())
    def test_cycle_exceeding_native_half_pixel_is_unknown(self):
        a,m=self.source();obs=list(self.fields(a,a,0));obs[2][...,0]=.6
        r,_=warp_state(a,a,np.full(m.shape,2,np.uint8),obs);self.assertFalse(r.any())
    def test_semantic_reseed_keeps_prediction_provenance(self):
        m=np.zeros((64,64),bool);m[16:48,16:48]=True;r=reseed(np.zeros(m.shape,np.uint8),m)
        self.assertEqual(r[32,32],3);self.assertEqual(r[0,0],4);self.assertFalse(np.isin(r,[1,2]).any())
    def test_measurement_never_promotes_semantics_to_observation(self):
        a,m=self.source();s=np.where(m,3,4).astype(np.uint8);r,_=warp_state(a,a,s,self.fields(a,a,0))
        self.assertFalse(np.isin(r,[1,2]).any());self.assertTrue(np.array_equal(r,s))
    def test_two_semantic_votes_cannot_complete_native_thin_labels(self):
        m=np.zeros((12,12),bool);r,_=fuse(m,np.full(m.shape,3,np.uint8),np.full(m.shape,3,np.uint8))
        self.assertFalse(r.any())
    def test_model_endpoint_is_not_forward_state(self):
        m=np.zeros((8,8),bool);m[2:5,2:5]=True;r=reverse_observation(m)
        self.assertTrue(np.array_equal(r==3,m));self.assertFalse(np.isin(r,[1,2]).any())
    def test_contradictory_endpoint_cannot_confirm_new_rod(self):
        m=np.zeros((12,12),bool);r,_=fuse(m,np.full(m.shape,2,np.uint8),np.full(m.shape,4,np.uint8))
        self.assertFalse(r.any())
    def test_manual_keep_overrides_both_foreground_votes(self):
        m=np.zeros((12,12),bool);s=np.full(m.shape,2,np.uint8);r,_=fuse(m,s,s,np.ones_like(m))
        self.assertFalse(r.any())
    def test_outside_original_transport_is_unknown(self):
        a,m=self.source();b=np.roll(a,1,axis=1);r,_=warp_state(a,b,np.full(m.shape,2,np.uint8),self.fields(a,b))
        self.assertFalse(r[:,0].any())
    def test_invalid_native_provenance_rejected(self):
        a,m=self.source()
        with self.assertRaises(ValueError):warp_state(a,a,np.full(m.shape,255,np.uint8))

if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(NativeEvidence))
    p=Q/'native-contract-first-result.json';assert not p.exists()
    p.write_text(json.dumps({'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),
        'generated_counterexamples_not_real_removal_success':True,'helper_SHA256':hashlib.sha256((Q/'native_temporal.py').read_bytes()).hexdigest()},indent=2)+'\n')
    raise SystemExit(0 if result.wasSuccessful() else 2)
