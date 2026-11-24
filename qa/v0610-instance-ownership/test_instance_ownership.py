import unittest
import numpy as np
from instance_ownership import selected_core,instance_votes

class OwnershipTests(unittest.TestCase):
    def fixture(self):
        rgb=np.full((7,22,40,3),40,np.uint8);selected=np.zeros(rgb.shape[:3],bool)
        for i in range(7):
            x=5+2*i
            # A translating material pattern distinguishes the correspondence
            # from a constant-colour stationary competitor.
            rgb[i,7:15,x:x+7]=np.arange(7)[None,:,None]*12+100
            selected[i,7:15,x:x+7]=True
        cores=np.stack([selected_core(s,np.full(s.shape,140)) for s in selected])
        def pair(a,b):
            f=np.zeros((22,40,2),np.float32);f[...,0]=2*(b-a)
            return f,-f
        return rgb,cores,pair

    def test_later_unselected_edge_reaches_other_confirmed_cores(self):
        rgb,cores,pair=self.fixture();votes,_=instance_votes(rgb,cores,3,pair)
        self.assertGreaterEqual(int(votes[10,14]),2)

    def test_unrelated_moving_water_cannot_vote_as_instance(self):
        rgb,cores,pair=self.fixture();votes,_=instance_votes(rgb,cores,3,pair)
        self.assertFalse(votes[:5].any())

    def test_no_confirmed_core_no_selection_expansion(self):
        rgb,cores,pair=self.fixture();cores[:]=False
        self.assertFalse(instance_votes(rgb,cores,3,pair)[0].any())

    def test_broken_reverse_mapping_does_not_propagate(self):
        rgb,cores,pair=self.fixture()
        def bad(a,b):
            f,r=pair(a,b);return f,np.zeros_like(r)
        self.assertFalse(instance_votes(rgb,cores,3,bad)[0].any())

    def test_stationary_parked_object_has_no_motion_ownership(self):
        rgb,cores,pair=self.fixture()
        def fixed(a,b):
            f,_=pair(a,b);return np.zeros_like(f),np.zeros_like(f)
        self.assertFalse(instance_votes(rgb,cores,3,fixed)[0].any())

    def test_endpoint_frames_can_use_two_other_views_on_one_side(self):
        rgb,cores,pair=self.fixture();self.assertGreaterEqual(int(instance_votes(rgb,cores,0,pair)[0][10,8]),2)

    def test_inputs_are_not_mutated(self):
        rgb,cores,pair=self.fixture();r=rgb.copy();c=cores.copy();instance_votes(rgb,cores,3,pair)
        np.testing.assert_array_equal(r,rgb);np.testing.assert_array_equal(c,cores)

    def test_flat_overlap_without_any_photometric_motion_evidence_stays_unknown(self):
        rgb,cores,pair=self.fixture()
        for i in range(7):rgb[i,7:15,5+2*i:12+2*i]=180
        self.assertEqual(int(instance_votes(rgb,cores,3,pair)[0][10,14]),0)

if __name__=='__main__':unittest.main()
