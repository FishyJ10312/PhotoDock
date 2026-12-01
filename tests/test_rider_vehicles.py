"""Geometry/decoder controls, not a claim about learned rider accuracy."""
import unittest
from unittest.mock import patch
import numpy as np
from small_people import decode_boxes,rider_vehicle_mask
from people_mask import PersonMasker

class RiderVehicleTests(unittest.TestCase):
    def test_reuse_detector_classes_without_turning_cars_or_people_into_cycles(self):
        a=np.zeros((1,8400,85),np.float32)
        for i,label in [(10,0),(300,1),(500,2),(700,3)]:
            a[0,i,:4]=[.5,.5,np.log(4),np.log(6)];a[0,i,4]=.9;a[0,i,5+label]=.9
        before=a.copy()
        self.assertEqual(len(decode_boxes(a,1)),1)
        self.assertEqual(len(decode_boxes(a,1,classes=(1,3))),2)
        self.assertEqual(len(decode_boxes(a,1,classes=(3,))),1)
        np.testing.assert_array_equal(a,before)

    def test_confirmed_rider_excludes_wheels_and_preserves_outside(self):
        p=np.zeros((600,800),bool);p[150:245,340:390]=True;original=p.copy()
        mask,n=rider_vehicle_mask(p,[[280,220,200,160,.9]])
        self.assertEqual(n,1);self.assertTrue(mask[372,290]);self.assertTrue(mask[375,468])
        self.assertFalse(mask[390,380]);self.assertFalse(mask[200,380])
        np.testing.assert_array_equal(p,original)

    def test_unridden_weak_side_bystander_fragment_and_huge_box_are_rejected(self):
        box=[280,220,200,160,.9];blank=np.zeros((600,800),bool)
        for region in [(0,0,0,0),(265,150,285,245),(360,200,366,207)]:
            p=blank.copy();x0,y0,x1,y1=region;p[y0:y1,x0:x1]=True
            m,n=rider_vehicle_mask(p,[box]);self.assertEqual(n,0);self.assertFalse(m.any())
        p=blank.copy();p[150:245,340:390]=True
        for rejected in [[280,220,200,160,.59],[0,0,799,599,.99],[-400,-300,20,30,.9]]:
            m,n=rider_vehicle_mask(p,[rejected]);self.assertFalse(m.any());self.assertEqual(n,0)

    def test_border_crop_and_candidate_budget_are_bounded(self):
        p=np.zeros((600,800),bool);p[:70,40:100]=True
        m,n=rider_vehicle_mask(p,[[-20,-10,220,160,.9]])
        self.assertEqual(n,1);self.assertTrue(m[0,0]);self.assertFalse(m[-1,-1])
        # The seventeenth box may not trigger an unbounded crowd pass.
        m,n=rider_vehicle_mask(p,[[0,0,1,1,.9]]*16+[[-20,-10,220,160,.9]])
        self.assertEqual(n,0)
        with self.assertRaises(ValueError):rider_vehicle_mask(p.astype(np.float32),[])

    def test_opt_out_preserves_legacy_and_enabled_path_keeps_water_unmasked(self):
        model=PersonMasker.__new__(PersonMasker);model.detail_frames=model.detail_boxes=model.detail_limited=0;model.enable_detail=False
        rgb=np.zeros((900,1200,3),np.uint8);p=np.zeros((900,1200),np.float32);p[180:310,430:490]=.95
        def detect(_rgb,classes=(0,)):
            return [[350,280,260,200,.9]] if classes==(1,3) else []
        with patch.object(model,'probability',side_effect=lambda im:p if im.shape==rgb.shape else np.zeros(im.shape[:2],np.float32)),patch.object(model,'_detect',side_effect=detect) as det:
            legacy=model.predict(rgb);det.assert_not_called();self.assertFalse(legacy[460,370])
            model.enable_detail=True;updated=model.predict(rgb)
        self.assertTrue(updated[460,370]);self.assertFalse(updated[650:850,20:1100].any())
        self.assertEqual(model.recipe()['small_people']['rider_vehicles']['accepted'],1)
        self.assertTrue((updated|legacy==updated).all())

if __name__=='__main__':unittest.main()
