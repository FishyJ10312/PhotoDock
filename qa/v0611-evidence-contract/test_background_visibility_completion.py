import unittest
import numpy as np
from background_visibility_completion import complete

class VisibilityCompletionTests(unittest.TestCase):
    def setUp(self):
        rng=np.random.default_rng(61111);self.rgb=np.stack([rng.integers(40,180,(24,32,3),dtype=np.uint8)]*6)
        self.visible=np.ones((6,24,32),bool);self.visible[0]=False;self.occupied=np.zeros_like(self.visible)
    def test_measured_hole_recovers_exact_background_without_modifying_RGB(self):
        saved=self.rgb.copy();v,_=complete(self.rgb,self.visible,self.occupied)
        self.assertTrue(v[0,5:19,5:27].all());np.testing.assert_array_equal(self.rgb,saved)
    def test_whole_cast_shadow_is_not_unshadowed_background(self):
        self.rgb[0]=(self.rgb[0].astype(float)*.6).astype(np.uint8)
        v,_=complete(self.rgb,self.visible,self.occupied);self.assertFalse(v[0].any())
    def test_selected_legs_or_frame_are_never_background_even_with_matching_RGB(self):
        self.occupied[0,4:20,10:15]=True;v,_=complete(self.rgb,self.visible,self.occupied)
        self.assertFalse(v[0,4:20,10:15].any())
    def test_two_clear_views_cannot_recursively_create_a_third(self):
        self.visible[:4]=False;v,_=complete(self.rgb,self.visible,self.occupied)
        self.assertFalse(v[:4].any())
    def test_moving_water_is_not_certified_by_one_matching_colour(self):
        for i in range(1,6):self.rgb[i]=np.roll(self.rgb[i],i,axis=1)
        v,_=complete(self.rgb,self.visible,self.occupied);self.assertFalse(v[0].any())
    def test_one_dimensional_pool_ledge_is_not_enough_surface_evidence(self):
        self.rgb[:]=np.arange(32,dtype=np.uint8)[None,None,:,None]*3+20
        v,_=complete(self.rgb,self.visible,self.occupied);self.assertFalse(v[0].any())

if __name__=='__main__':unittest.main()
