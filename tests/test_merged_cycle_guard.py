import unittest
import cv2
import numpy as np
from rider_guard import ParkedCycleGuard,rectangle_union_area

class MergedCycleGuardTests(unittest.TestCase):
    def setUp(self):
        y,x=np.indices((900,1200));g=((x//9+y//7)%2*35+90).astype(np.uint8)
        self.rgb=np.stack([g,g+10,g+20],axis=2)
        self.empty=np.zeros((900,1200),bool);self.person=self.empty.copy();self.person[180:340,360:440]=True
        self.anchors=[[220,280,180,180,.9],[410,280,180,180,.8]]
        self.merged=[220,280,370,180,.9]
    def guard(self,anchors=None):
        g=ParkedCycleGuard();g.filter(self.empty,self.anchors if anchors is None else anchors,None,rgb=self.rgb,excluded=self.empty);return g

    def test_merged_stationary_bikes_preserve_samples_but_not_person_mask(self):
        g=self.guard();current=self.rgb.copy();current[self.person]=[210,60,40];excluded=self.person.copy()
        self.assertEqual(g.filter(self.person,[self.merged],None,rgb=current,excluded=excluded),[])
        self.assertEqual(g.recipe()['merged_footprint_guard']['blocked'],1)
        self.assertTrue(np.array_equal(excluded,self.person));self.assertTrue(np.array_equal(g.reference,self.rgb))

    def test_new_moving_vehicle_texture_keeps_removal(self):
        g=self.guard();current=self.rgb.copy()
        cv2.circle(current,(310,388),55,(8,9,10),12);cv2.line(current,(260,420),(525,350),(230,25,45),14)
        self.assertEqual(g.filter(self.person,[self.merged],None,rgb=current,excluded=self.person),[self.merged])
        self.assertEqual(g.recipe()['merged_footprint_guard']['checks'],1)
        self.assertEqual(g.recipe()['merged_footprint_guard']['blocked'],0)

    def test_camera_motion_and_small_exposure_change_are_compensated(self):
        g=self.guard();forward=np.array([[1.,0,40.],[0,1,-18.]])
        current=cv2.warpAffine(self.rgb+6,forward,(1200,900));mask=cv2.warpAffine(self.person.astype(np.uint8),forward,(1200,900))>0
        box=[260,262,370,180,.9]
        self.assertEqual(g.filter(mask,[box],[[1,0,-40],[0,1,18]],rgb=current,excluded=mask),[])
        self.assertEqual(g.recipe()['merged_footprint_guard']['blocked'],1)

    def test_no_visible_evidence_or_large_exposure_change_fails_closed(self):
        for rgb,excluded in [(self.rgb,np.ones_like(self.empty)),(self.rgb+30,self.person)]:
            g=self.guard();self.assertEqual(g.filter(self.person,[self.merged],None,rgb=rgb,excluded=excluded),[self.merged])
        g=self.guard();self.assertEqual(g.filter(self.person,[self.merged],None),[self.merged])

    def test_nested_anchors_and_low_union_coverage_do_not_enable_fallback(self):
        g=self.guard([[220,280,180,180,.9],[240,300,140,140,.8]])
        self.assertFalse(g._multiple_anchors(np.array([220,280]),np.array([590,460])))
        g=self.guard();self.assertFalse(g._multiple_anchors(np.array([0,200]),np.array([800,600])))
        self.assertEqual(rectangle_union_area([(0,0,10,10),(5,0,15,10)]),150)

    def test_reference_memory_is_bounded_and_only_allocated_when_useful(self):
        g=ParkedCycleGuard();large=cv2.resize(self.rgb,(3840,2160));empty=np.zeros(large.shape[:2],bool)
        g.filter(empty,[[100,100,250,200,.9],[400,100,250,200,.9]],None,rgb=large,excluded=empty)
        self.assertEqual(g.reference.shape,(720,1280,3));self.assertLessEqual(g.recipe()['merged_footprint_guard']['reference_bytes'],1280*720*4)
        g=self.guard(self.anchors[:1]);self.assertEqual(g.reference.shape,self.rgb.shape)
        self.assertLessEqual(g.recipe()['merged_footprint_guard']['reference_bytes'],1280*900*4)
        g=self.guard([]);self.assertIsNone(g.reference)
