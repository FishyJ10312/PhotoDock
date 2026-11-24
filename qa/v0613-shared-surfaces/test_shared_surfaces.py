import copy,unittest,hashlib
import cv2,numpy as np
from shared_surfaces import fit_fields,support_map,apply,signature,warp_source,colour_mean,observe

def anchors(two=True):
    xx,yy=np.meshgrid(np.arange(15,315,20),np.arange(15,235,20));ref=np.column_stack((xx.ravel(),yy.ravel())).astype(np.float32)
    shift=np.where(ref[:,0]<160,1.,-1.) if two else np.ones(len(ref))
    src=ref.copy();src[:,0]-=shift
    return {'src':src,'ref':ref.copy(),'reverse_ref':ref.copy(),'reverse_src':src.copy(),
            'reference_indices':np.arange(len(ref)),'cycles':np.zeros(len(ref),np.float32)}

class SharedSurfacesTests(unittest.TestCase):
    def test_two_motion_surfaces_hold_out_below_original_threshold(self):
        m=anchors();single=np.linalg.lstsq(np.column_stack((m['src'],np.ones(len(m['src'])))),m['ref'],rcond=None)[0].T
        self.assertGreater(np.linalg.norm(apply(single,m['src'])-m['ref'],axis=1).max(),.5)
        fields=fit_fields(m,(240,320));accepted=[r for r in fields['models'] if r['accepted']]
        self.assertEqual(len(accepted),2)
        self.assertTrue(all(r['maximum_holdout_px']<.001 and r['maximum_roundtrip_px']<.001 for r in accepted))
        self.assertFalse(fields['complete_removal_quality_accepted'])
    def test_no_local_texture_can_use_a_supported_larger_surface(self):
        fields=fit_fields(anchors(False),(240,320));support=support_map(fields,(240,320))
        self.assertTrue((support[70:120,70:120]>=0).all())
        self.assertTrue(fields['accepted'])
    def test_spatial_holdout_is_not_refitted_or_filtered_by_residual(self):
        m=anchors(False);fixed=m['reverse_ref'];held=((fixed[:,0]//64+fixed[:,1]//64).astype(int)%2)==1
        m['ref'][held,0]+=1.2
        fields=fit_fields(m,(240,320));self.assertFalse(fields['accepted'])
        self.assertIn('unfiltered_holdout_exceeds_half_pixel',[r['reason'] for r in fields['models']])
    def test_observed_cycle_bias_rejects_a_geometrically_plausible_fit(self):
        m=anchors(False);m['cycles'][:]=.31;f=fit_fields(m,(240,320));self.assertFalse(f['accepted'])
        self.assertIn('observed_cycle_exceeds_point_three',[r['reason'] for r in f['models']])
    def test_collinear_anchors_do_not_invent_a_surface(self):
        m=anchors(False)
        for key in ['src','ref','reverse_ref','reverse_src']:m[key][:,1]=100
        self.assertFalse(fit_fields(m,(240,320))['accepted'])
    def test_support_does_not_extrapolate_outside_discovery_hull(self):
        fields=fit_fields(anchors(False),(240,320));s=support_map(fields,(240,320))
        self.assertEqual(s[0,0],-1);self.assertEqual(s[-1,-1],-1)
    def test_geometry_binding_changes_for_new_sampling_or_source_scope(self):
        old=signature('source','a'*64,'main',np.eye(3),np.eye(3),'b'*64)
        delta=np.eye(3);delta[0,2]=.2
        self.assertNotEqual(old,signature('source','a'*64,'main',np.eye(3),delta,'b'*64))
        self.assertNotEqual(old,signature('source','a'*64,'different-main',np.eye(3),np.eye(3),'b'*64))
    def test_identical_composed_matrix_moves_RGB_and_every_positive_mask_contribution(self):
        rgb=np.zeros((20,24,3),np.float32);fg=np.zeros((20,24),bool);fg[8:10,11:13]=True;rgb[fg]=[1,.3,.1]
        keep=np.zeros_like(fg);keep[2:4,3:5]=True;base=np.array([[1,0,.3],[0,1,-.2],[0,0,1.]])
        delta=np.array([[1,0,.25],[0,1,.125],[0,0,1.]])
        out,mask,k,v,mat=warp_source(rgb,fg,keep,base,delta,(20,24))
        np.testing.assert_allclose(mat,delta@base)
        np.testing.assert_array_equal(mask,out[...,0]>0)
        expected=cv2.warpPerspective(keep.astype(np.float32),mat,(24,20),flags=cv2.INTER_LINEAR)>0
        np.testing.assert_array_equal(k,expected)
        np.testing.assert_array_equal(rgb[fg],np.tile([1,.3,.1],(int(fg.sum()),1)).astype(np.float32))
    def test_three_geometric_views_do_not_make_two_clean_colour_donors_sufficient(self):
        p=np.ones((3,10,10,3),np.float32)*.4;e=np.ones((3,10,10),bool);e[2]=False;d=np.ones((10,10),bool);base=np.zeros((10,10,3),np.float32)
        r=colour_mean(p,e,d,base);self.assertFalse(r['accepted']);np.testing.assert_array_equal(r['output'],base)
    def test_colour_mean_contains_only_real_unadjusted_photons_and_keeps_outside(self):
        p=np.random.default_rng(613).random((4,10,10,3),dtype=np.float32);e=np.ones((4,10,10),bool);e[0,4,4]=False;d=np.zeros((10,10),bool);d[3:7,3:7]=True;base=np.zeros((10,10,3),np.float32)
        r=colour_mean(p,e,d,base);self.assertTrue(r['accepted']);expected=np.where(e[...,None],p,0).sum(0)/e.sum(0,dtype=np.int16)[...,None]
        np.testing.assert_array_equal(r['output'][d],expected[d]);np.testing.assert_array_equal(r['output'][~d],base[~d])
    def test_unknown_shadow_regions_cannot_provide_anchors(self):
        rgb=np.random.default_rng(6132).integers(0,255,(160,160,3),dtype=np.uint8);visible=np.ones((160,160),bool)
        r=observe(rgb,visible,np.ones_like(visible));self.assertEqual(r['retained'],0)

if __name__=='__main__':unittest.main()
