"""Known geometry through the actual mask, shadow and parking consumers."""
import unittest
import cv2
import numpy as np

from imaging import warp_exclusion_mask
from attached_shadows import map_supports
from rider_guard import ParkedCycleGuard


class ProjectiveExclusionTests(unittest.TestCase):
    def setUp(self):
        self.matrix=np.float64([[1,.01,4],[-.005,1,6],[.00005,-.00003,1]])

    def test_thin_leg_and_wheel_masks_exclude_every_interpolated_source_contribution(self):
        mask=np.zeros((96,128),bool)
        cv2.circle(mask.view(np.uint8),(55,60),15,1,1)
        mask[20:60,40]=True
        before=mask.copy()
        for matrix in (self.matrix,self.matrix*3.14159265359,self.matrix*-.75,
                       np.eye(3),np.float64([[1,0,.03125],[0,1,.03125],[0,0,1]])):
            expected=cv2.warpPerspective(mask.astype(np.float32),matrix,(128,96),flags=cv2.INTER_LINEAR)>0
            np.testing.assert_array_equal(warp_exclusion_mask(mask,matrix,mask.shape),expected)
        np.testing.assert_array_equal(mask,before)

    def test_shadow_box_and_foot_are_projected_together(self):
        item={'box':(20,20,30,30),'foot':(35,50)}
        result=map_supports([item],self.matrix,(96,128))
        self.assertEqual(len(result),1)
        p=np.float64([[20,20],[50,20],[20,50],[50,50],[35,50]])
        full=np.column_stack([p,np.ones(len(p))])@self.matrix.T
        expected=full[:,:2]/full[:,2:]
        np.testing.assert_allclose(result[0]['foot'],expected[4],atol=1e-6)
        x0,y0=expected[:4].min(0);x1,y1=expected[:4].max(0)
        np.testing.assert_allclose(result[0]['box'],[x0,y0,x1-x0,y1-y0],atol=1e-6)

    def test_parked_cycle_is_retained_after_true_perspective_camera_motion(self):
        height,width=900,1200;yy,xx=np.mgrid[:height,:width]
        base=np.clip(120+35*np.sin(xx*.04)+30*np.cos(yy*.03),0,255).astype(np.uint8)
        rgb=np.repeat(base[:,:,None],3,axis=2)
        blank=np.zeros((height,width),bool);box=[350,280,260,200,.9]
        guard=ParkedCycleGuard();guard.filter(blank,[box],None,rgb=rgb,excluded=blank)
        camera=np.linalg.inv(self.matrix)
        source=cv2.warpPerspective(rgb,camera,(width,height))
        person=blank.copy();person[180:310,430:490]=True
        source_person=cv2.warpPerspective(person.astype(np.float32),camera,(width,height))>0
        source[source_person]=[220,30,20]
        corners=np.float64([[350,280],[610,280],[350,480],[610,480]])
        projected=cv2.perspectiveTransform(corners[None],camera)[0];lo=projected.min(0);hi=projected.max(0)
        moved=[*lo,*(hi-lo),.9]
        self.assertEqual(guard.filter(source_person,[moved],self.matrix,rgb=source,excluded=source_person),[])
        self.assertEqual(guard.recipe()['blocked_vehicle_extensions'],1)

    def test_horizon_crossing_and_singular_transforms_never_clear_pixels(self):
        mask=np.zeros((96,128),bool);mask[20:40,30:60]=True
        bad=(np.zeros((3,3)),np.float64([[1,0,0],[0,1,0],[-.02,0,1]]),np.full((3,3),np.nan))
        for matrix in bad:
            with self.assertRaises(ValueError):warp_exclusion_mask(mask,matrix,mask.shape)
            with self.assertRaises(ValueError):map_supports([{'box':(20,20,30,30),'foot':(35,50)}],matrix,mask.shape)


if __name__=='__main__':unittest.main()
