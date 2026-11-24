import unittest
import numpy as np
from instance_regions import whole_region_evidence

class RegionEvidenceTests(unittest.TestCase):
    def fixture(self):
        c=np.zeros((12,12),bool);c[3:9,4:8]=True
        return c,np.zeros_like(c),np.ones((6,12,12),bool)

    def test_whole_moving_part_with_three_clear_sources(self):
        c,p,v=self.fixture();extra,rows=whole_region_evidence(c,p,v,ownership=c)
        np.testing.assert_array_equal(extra,c);self.assertEqual(len(rows[0]['same_whole_clear_sources']),6)

    def test_broad_semantics_do_not_select_water_without_target_ownership(self):
        c,p,v=self.fixture();self.assertFalse(whole_region_evidence(c,p,v,ownership=np.zeros_like(c))[0].any())

    def test_one_background_marker_rejects_entire_component(self):
        c,p,v=self.fixture();p[3,4]=True
        self.assertFalse(whole_region_evidence(c,p,v,ownership=c)[0].any())

    def test_per_pixel_clear_sources_do_not_fake_whole_visibility(self):
        c,p,v=self.fixture();v[:]=False
        v[:3,3:6]=True;v[3:,6:9]=True
        self.assertFalse(whole_region_evidence(c,p,v,ownership=c)[0].any())

    def test_no_partial_acceptance_when_original_ownership_gate_fails(self):
        c,p,v=self.fixture();o=c.copy();o[6:9]=False
        self.assertFalse(whole_region_evidence(c,p,v,ownership=o)[0].any())

    def test_inputs_unchanged(self):
        c,p,v=self.fixture();saved=[a.copy() for a in (c,p,v)]
        whole_region_evidence(c,p,v,ownership=c)
        for a,b in zip(saved,(c,p,v)):np.testing.assert_array_equal(a,b)

    def test_recover_whole_part_instead_of_clipping_to_sparse_flow_anchors(self):
        c,p,v=self.fixture();seeds=np.zeros_like(c);seeds[3:5,4:6]=True
        np.testing.assert_array_equal(whole_region_evidence(c,p,v,seeds=seeds)[0],c)

    def test_one_accidental_anchor_does_not_clear_a_whole_water_component(self):
        c,p,v=self.fixture();seeds=np.zeros_like(c);seeds[3,4]=True
        self.assertFalse(whole_region_evidence(c,p,v,seeds=seeds)[0].any())

    def test_sufficient_anchors_still_cannot_override_background_marker(self):
        c,p,v=self.fixture();p[8,7]=True
        self.assertFalse(whole_region_evidence(c,p,v,seeds=c)[0].any())

if __name__=='__main__':unittest.main()
