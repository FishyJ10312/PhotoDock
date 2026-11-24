"""Generated appearance controls, not learned rider accuracy or real footage."""
import hashlib,unittest
import cv2
import numpy as np
from rider_guard import ParkedCycleGuard
from small_people import confirmed_rider_boxes,rider_vehicle_mask
from people_motion import PersonExcludedMean


class CrossingRiderGuardTests(unittest.TestCase):
    def setUp(self):
        self.box=[350,280,260,200,.9]
        y,x=np.indices((900,1200));g=((x//9+y//7)%2*35+90).astype(np.uint8)
        self.rgb=np.stack([g,g+10,g+20],axis=2)
        self.empty=np.zeros((900,1200),bool)
        self.person=self.empty.copy();self.person[180:310,430:490]=True

    def guard(self,*,rgb=True,anchors=None):
        guard=ParkedCycleGuard()
        guard.filter(self.empty,[self.box] if anchors is None else anchors,None,
                     rgb=self.rgb if rgb else None,excluded=self.empty if rgb else None)
        return guard

    def moving_texture(self):
        current=self.rgb.copy();y,x=np.indices((200,260))
        g=(((x+350)//7+(y+280)//11)%2*35+90).astype(np.uint8)
        current[280:480,350:610]=np.stack([g,g+10,g+20],axis=2)
        current[self.person]=[230,20,40]
        return current

    def test_one_anchor_remembers_bounded_rgb_and_no_rgb_keeps_old_protection(self):
        guard=self.guard();self.assertIsNotNone(guard.reference)
        self.assertLessEqual(guard.reference.nbytes+guard.reference_excluded.nbytes,1280*900*4)
        guard=self.guard(rgb=False)
        self.assertEqual(guard.filter(self.person,[self.box],None,rgb=self.moving_texture(),excluded=self.person),[])
        self.assertEqual(guard.single_checks,0);self.assertEqual(guard.single_unknown,1)
        guard=ParkedCycleGuard();guard.filter(self.empty,[],None,rgb=self.rgb,excluded=self.empty)
        self.assertIsNone(guard.reference)

    def test_stationary_cycle_and_unmasked_structure_survive_passing_person(self):
        guard=self.guard();current=self.rgb.copy();current[self.person]=[230,20,40]
        original=current.copy();excluded=self.person.copy()
        self.assertTrue(confirmed_rider_boxes(self.person,[self.box]))
        self.assertEqual(guard.filter(self.person,[self.box],None,rgb=current,excluded=excluded),[])
        self.assertEqual(guard.single_geometry_releases,0)
        np.testing.assert_array_equal(current,original);np.testing.assert_array_equal(excluded,self.person)

    def test_crossing_changed_cycle_same_footprint_is_released_after_real_geometry(self):
        guard=self.guard();current=self.moving_texture()
        self.assertEqual(guard.filter(self.person,[self.box],None,rgb=current,excluded=self.person),[self.box])
        self.assertEqual(guard.single_geometry_releases,1);self.assertEqual(guard.blocked,0)
        self.assertEqual(guard.single_checks,1)
        # RGB change alone does not create rider eligibility.
        guard=self.guard();self.assertEqual(guard.filter(self.empty,[self.box],None,rgb=current,excluded=self.empty),[])
        self.assertEqual(guard.single_checks,0)

    def test_alignment_jitter_and_small_exposure_preserve_stationary_cycle(self):
        motions=[np.array([[1.,0,40.],[0,1,-18.]]),cv2.getRotationMatrix2D((600,450),.35,1.001)]
        motions[1][:,2]+=[.7,-.4]
        for forward in motions:
            with self.subTest(forward=forward.tolist()):
                guard=self.guard();current=cv2.warpAffine(self.rgb+6,forward,(1200,900))
                person=cv2.warpAffine(self.person.astype(np.uint8),forward,(1200,900),flags=cv2.INTER_NEAREST)>0
                corners=np.array([[[350.,280.],[610.,280.],[350.,480.],[610.,480.]]],np.float32)
                mapped=cv2.transform(corners,forward)[0];lo,hi=mapped.min(0),mapped.max(0)
                shifted=[float(lo[0]),float(lo[1]),float(hi[0]-lo[0]),float(hi[1]-lo[1]),.9]
                self.assertEqual(guard.filter(person,[shifted],cv2.invertAffineTransform(forward),rgb=current,excluded=person),[])
                self.assertEqual(guard.single_geometry_releases,0)

    def test_illumination_shadow_and_unknown_observations_never_release_parking(self):
        # Large brightness changes and deep shadows are unknown, not motion.
        smooth_shadow=self.rgb.astype(np.float32)
        factors=np.linspace(.65,1.,260,dtype=np.float32)[None,:,None]
        smooth_shadow[280:480,350:610]*=factors
        smooth_shadow=np.clip(smooth_shadow,0,255).astype(np.uint8)
        controls=[('large_brightness',self.rgb+30,self.person),
                  ('smooth_shadow',smooth_shadow,self.person),
                  ('deep_darkness',(self.rgb*.1).astype(np.uint8),self.person),
                  ('fully_masked',self.moving_texture(),np.ones_like(self.empty))]
        for name,current,excluded in controls:
            with self.subTest(name=name):
                guard=self.guard()
                self.assertEqual(guard.filter(self.person,[self.box],None,rgb=current,excluded=excluded),[])
                self.assertEqual(guard.single_geometry_releases,0)
        guard=self.guard();self.assertEqual(guard.filter(self.person,[self.box],None),[])
        # A textureless parked footprint cannot supply structure proof.
        flat=np.full_like(self.rgb,120);guard=ParkedCycleGuard()
        guard.filter(self.empty,[self.box],None,rgb=flat,excluded=self.empty)
        self.assertEqual(guard.filter(self.person,[self.box],None,rgb=self.moving_texture(),excluded=self.person),[])

    def test_person_fringe_and_changes_outside_anchor_cannot_supply_release_evidence(self):
        guard=self.guard();current=self.rgb.copy()
        near=cv2.dilate(self.person.astype(np.uint8),np.ones((7,7),np.uint8)).astype(bool)
        current[near]=[250,10,10]
        self.assertEqual(guard.filter(self.person,[self.box],None,rgb=current,excluded=self.person),[])
        guard=self.guard();current=self.rgb.copy();current[550:850]=[20,210,230]
        self.assertEqual(guard.filter(self.person,[self.box],None,rgb=current,excluded=self.person),[])

    def test_increased_support_cost_is_bounded_by_sixteen_candidates_and_shared_alignment(self):
        guard=self.guard();calls=[];original=guard._aligned_appearance
        def aligned(*args,**kwargs):calls.append(1);return original(*args,**kwargs)
        guard._aligned_appearance=aligned
        guard.filter(self.person,[self.box]*17,None,rgb=self.rgb,excluded=self.person)
        self.assertEqual(guard.single_checks,16);self.assertEqual(len(calls),1)
        self.assertEqual(guard.blocked,16)
        # Overlapping/duplicate anchors cannot multiply the work to 16x16.
        guard=self.guard(anchors=[self.box]*16)
        guard.filter(self.person,[self.box]*16,None,rgb=self.moving_texture(),excluded=self.person)
        self.assertEqual(guard.single_checks,16)

    def test_clear_samples_restore_parked_texture_without_fabricating_unseen_background(self):
        shape=(900,1200,3);stack=PersonExcludedMean(5,shape);guard=self.guard()
        truth=self.rgb.astype(np.float32)/255.;snapshots=[]
        try:
            for index in range(5):
                rgb=self.moving_texture() if index==2 else self.rgb.copy()
                person=self.person if index==2 else self.empty
                boxes=guard.filter(person,[self.box],None,rgb=rgb,excluded=person)
                vehicle,_=rider_vehicle_mask(person,boxes)
                exclude=vehicle|person
                # A region never exposed in any input must stay reference RGB.
                exclude[40:45,40:45]=True
                pixels=rgb.astype(np.float32)/255.
                snapshots.extend([(rgb,hashlib.sha256(rgb.tobytes()).hexdigest()),
                                  (pixels,hashlib.sha256(pixels.tobytes()).hexdigest())])
                stack.add(index,pixels,np.ones(shape[:2],bool),exclude)
            output,report=stack.finish()
            np.testing.assert_allclose(output[320:480,350:610],truth[320:480,350:610],atol=1e-7)
            np.testing.assert_array_equal(output[40:45,40:45],truth[40:45,40:45])
            self.assertEqual(report['fallback_pixels'],25)
            self.assertFalse(report['inpainting']);self.assertFalse(report['shadow_cleanup'])
            for source,sha in snapshots:self.assertEqual(hashlib.sha256(source.tobytes()).hexdigest(),sha)
        finally:stack.close()


if __name__=='__main__':unittest.main()
