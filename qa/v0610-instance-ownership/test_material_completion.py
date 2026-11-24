import unittest
import numpy as np
from material_completion import observed_materials,whole_material_support

class MaterialBoundaryTests(unittest.TestCase):
    def test_whole_leg_and_its_mixed_edge_supported_by_observed_material(self):
        b=np.full((30,3),.1,np.float32);f=np.array([.7,.6,.5],np.float32)
        # Keep generated positives away from the exact float32 threshold;
        # production retains the unchanged original 5% interval.
        alpha=np.linspace(.06,1,30,dtype=np.float32)
        current=b+alpha[:,None]*(f-b)
        ok,r=whole_material_support(current,b,[f]);self.assertTrue(ok);self.assertEqual(r['unsupported_pixels'],0)

    def test_one_incompatible_background_pixel_rejects_whole_region(self):
        b=np.full((30,3),.1,np.float32);f=np.array([.7,.6,.5],np.float32);c=np.broadcast_to(f,b.shape).copy();c[-1]=[.01,.9,.01]
        self.assertFalse(whole_material_support(c,b,[f])[0])

    def test_no_background_contrast_no_removal(self):
        b=np.full((12,3),.1,np.float32);self.assertFalse(whole_material_support(b,b,[[.7,.6,.5]])[0])

    def test_no_observed_foreground_does_not_invent_a_material(self):
        b=np.full((12,3),.1,np.float32);self.assertFalse(whole_material_support(b*2,b,[])[0])

    def test_material_bank_contains_only_actual_observed_samples(self):
        rgb=np.arange(300,dtype=np.float32).reshape(10,10,3)/300;rgb8=np.rint(rgb*255).astype(np.uint8);m=np.ones((10,10),bool)
        bank=observed_materials(rgb,rgb8,m)
        self.assertTrue(all(np.any(np.all(rgb.reshape(-1,3)==v,-1)) for v in bank))

    def test_no_photo_array_is_modified(self):
        b=np.full((12,3),.1,np.float32);c=np.full((12,3),.4,np.float32);saved=c.copy();whole_material_support(c,b,[[.7,.6,.5]]);np.testing.assert_array_equal(c,saved)

if __name__=='__main__':unittest.main()
