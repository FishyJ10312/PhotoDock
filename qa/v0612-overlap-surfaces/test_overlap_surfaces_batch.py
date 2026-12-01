import unittest,threading
from unittest.mock import patch
import numpy as np
from overlap_surfaces_batch import plan,linear,codes,Cancelled,BudgetExceeded

class OverlapSurfaceTests(unittest.TestCase):
    def fixture(self,seed=612):
        rng=np.random.default_rng(seed);rgb=rng.integers(40,160,(32,64,3),dtype=np.uint8);p=np.stack([linear(rgb)]*6)
        visible=np.ones((6,32,64),bool);visible[:3,:,40:]=False;visible[3:,:,:24]=False
        domain=np.zeros((32,64),bool);domain[4:28,4:60]=True
        base=linear(rgb);base[domain]=linear(np.minimum(rgb[domain].astype(int)+10,255))
        return p,visible,domain,base,linear(rgb)
    def test_whole_textured_surface_recovers_without_a_single_global_triplet(self):
        p,v,d,bg,truth=self.fixture();self.assertFalse(np.all(v[:,d],axis=1).any())
        result=plan(p,v,d,bg);self.assertTrue(result['accepted'],result['reason'])
        np.testing.assert_allclose(result['output'],truth,atol=1e-7)
        self.assertGreaterEqual(result['minimum_sources'],3);self.assertLessEqual(result['maximum_join_codes'],2)
        self.assertEqual(set(np.unique(result['donors'].sum(0)[d])),{3,6})
    def test_actual_original_photon_provenance_and_inputs_preserved(self):
        p,v,d,bg,truth=self.fixture();saved=[a.copy() for a in (p,v,d,bg)]
        result=plan(p,v,d,bg);self.assertTrue(result['accepted'])
        take=result['donors'];mean=np.where(take[...,None],p,0).sum(0)/np.maximum(take.sum(0,dtype=np.int16),1)[...,None]
        np.testing.assert_array_equal(result['output'][d],mean[d])
        for before,after in zip(saved,(p,v,d,bg)):np.testing.assert_array_equal(before,after)
    def test_incompatible_overlap_brightness_rejects_entire_domain(self):
        p,v,d,bg,_=self.fixture();p[3:]=linear(np.clip(codes(p[3:])+9,0,255))
        result=plan(p,v,d,bg);self.assertFalse(result['accepted']);np.testing.assert_array_equal(result['output'],bg)
    def test_parallax_is_rejected_rather_than_blurred(self):
        p,v,d,bg,_=self.fixture();p[3:]=np.roll(p[3:],1,axis=2)
        result=plan(p,v,d,bg);self.assertFalse(result['accepted']);np.testing.assert_array_equal(result['output'],bg)
    def test_one_manual_keep_pixel_preserves_the_whole_request(self):
        p,v,d,bg,_=self.fixture();keep=np.zeros_like(d);keep[8,8]=True
        result=plan(p,v,d,bg,protected=keep);self.assertFalse(result['accepted']);np.testing.assert_array_equal(result['output'],bg)
    def test_source_specific_keep_is_retained_without_freezing_every_frame(self):
        p,v,d,bg,truth=self.fixture();required=np.zeros_like(v);required[3,10:14,30:34]=True
        result=plan(p,v,d,bg,required_sources=required)
        self.assertTrue(result['accepted'],result['reason'])
        self.assertTrue(result['donors'][required].all())
        np.testing.assert_allclose(result['output'],truth,atol=1e-7)
    def test_required_source_without_clear_evidence_is_not_silently_omitted(self):
        p,v,d,bg,_=self.fixture();required=np.zeros_like(v);required[5,10,10]=True
        result=plan(p,v,d,bg,required_sources=required)
        self.assertFalse(result['accepted']);self.assertEqual(result['reason'],'required_source_not_certified_background')
    def test_two_background_views_at_one_pixel_do_not_become_three(self):
        p,v,d,bg,_=self.fixture();v[2:,10,10]=False
        result=plan(p,v,d,bg);self.assertFalse(result['accepted']);self.assertEqual(result['missing_pixels'],1)
    def test_one_dimensional_pool_ledge_never_proves_2D_correspondence(self):
        p,v,d,bg,_=self.fixture();rgb=np.broadcast_to(np.arange(64,dtype=np.float32)[None,:,None]*2+20,(32,64,3));p[:]=linear(rgb)
        result=plan(p,v,d,bg);self.assertFalse(result['accepted'])
    def test_unknown_pixels_outside_a_flat_patch_cannot_supply_its_texture(self):
        rng=np.random.default_rng(6123);rgb=rng.integers(10,220,(32,32,3),dtype=np.uint8)
        rgb[7:25,7:25]=80;p=np.stack([linear(rgb)]*6)
        v=np.zeros((6,32,32),bool);v[:,7:25,7:25]=True
        d=np.zeros((32,32),bool);d[8:24,8:24]=True;base=linear(rgb)
        result=plan(p,v,d,base)
        self.assertFalse(result['accepted'],'unobserved boundary texture must not certify an observed flat surface')
    def test_dynamic_water_with_no_consistent_three_view_texture_is_preserved(self):
        p,v,d,bg,_=self.fixture()
        for i in range(6):p[i]=np.roll(p[i],i,axis=1)
        result=plan(p,v,d,bg);self.assertFalse(result['accepted']);np.testing.assert_array_equal(result['output'],bg)
    def test_cancel_does_not_create_a_partial_sample_plan(self):
        p,v,d,bg,_=self.fixture();saved=bg.copy();stop=threading.Event()
        def progress(phase,index):
            if phase=='partition':stop.set()
        with self.assertRaises(Cancelled):plan(p,v,d,bg,cancel=stop,progress=progress)
        np.testing.assert_array_equal(bg,saved)
    def test_budget_at_final_checkpoint_never_returns_a_partial_plan(self):
        p,v,d,bg,_=self.fixture();saved=bg.copy();clock=[0.]
        def progress(phase,index):
            if phase=='ready':clock[0]=30.
        with patch('overlap_surfaces_batch.time.monotonic',side_effect=lambda:clock[0]):
            with self.assertRaises(BudgetExceeded):plan(p,v,d,bg,max_seconds=20,progress=progress)
        np.testing.assert_array_equal(bg,saved)

if __name__=='__main__':unittest.main()
