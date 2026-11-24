import unittest
import numpy as np
from dual_scale_regions import qualify

class DualScaleRegionsTests(unittest.TestCase):
    def setUp(self):
        self.actor=np.zeros((60,80),bool)
        self.actor[8:32,30:42]=True
        self.actor[30:49,30:33]=True;self.actor[30:49,39:42]=True
        self.actor[46:49,29:44]=True
        self.cores=np.zeros_like(self.actor);self.cores[14:18,33:38]=True
        self.constraints=np.zeros_like(self.actor)
        self.views=np.ones((5,60,80),bool);self.valid=np.ones_like(self.actor)
    def run_proposal(self,second=None):
        return qualify(self.actor,self.actor if second is None else second,self.cores,self.constraints,self.views,self.valid)
    def test_complete_connected_legs_and_frame_are_preserved_without_smoothing(self):
        kept,_=self.run_proposal();np.testing.assert_array_equal(kept,self.actor)
    def test_one_background_constraint_vetoes_entire_instance(self):
        self.constraints[47,42]=True;kept,_=self.run_proposal();self.assertFalse(kept.any())
    def test_different_per_pixel_donors_are_not_three_common_clean_views(self):
        self.views[:]=False;self.views[:3,:,:40]=True;self.views[2:,:,40:]=True
        kept,_=self.run_proposal();self.assertFalse(kept.any())
    def test_other_scale_missing_a_whole_object_is_not_approved(self):
        kept,_=self.run_proposal(np.zeros_like(self.actor));self.assertFalse(kept.any())
    def test_unanchored_water_or_parked_car_is_not_an_instance(self):
        self.actor[8:30,3:15]=True
        kept,_=self.run_proposal();self.assertFalse(kept[:,3:15].any());self.assertTrue(kept[15,35])
    def test_unknown_boundary_does_not_approve_partial_body(self):
        self.actor[0:10,30:42]=True;kept,_=self.run_proposal();self.assertFalse(kept.any())

if __name__=='__main__':unittest.main()
