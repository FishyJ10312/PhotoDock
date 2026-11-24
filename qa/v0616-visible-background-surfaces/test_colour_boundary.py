from pathlib import Path
import sys, unittest
Q=Path(__file__).resolve().parent
sys.path.insert(0,str(Q.parent/'v0613-shared-surfaces'))
import numpy as np
from shared_surfaces import colour_mean
from control_fixtures import fixtures
from photometric_observations import measurements_at_frozen_pose


class ColourBoundaryTest(unittest.TestCase):
    def test_geometry_under_light_cannot_return_adjusted_or_authorized_RGB(self):
        case=fixtures()[1]
        m,report=measurements_at_frozen_pose(case['reference'],case['source'])
        self.assertEqual(set(m),{'src','ref','reverse_src','reverse_ref','reference_indices','cycles'})
        self.assertTrue(report['no_adjusted_RGB_returned_to_composition'])
        self.assertEqual(len(m['src']),len(case['reference']['points']))

    def test_geometric_third_view_with_unknown_shadow_is_not_a_clean_colour(self):
        samples=np.full((3,8,8,3),.2,np.float32);samples[2]*=.55
        eligible=np.ones((3,8,8),bool);eligible[2]=False
        domain=np.ones((8,8),bool);baseline=np.full((8,8,3),.2,np.float32)
        result=colour_mean(samples,eligible,domain,baseline)
        self.assertFalse(result['accepted']);self.assertEqual(result['reason'],'fewer_than_three_clean_colour_sources')
        np.testing.assert_array_equal(result['output'],baseline)


if __name__=='__main__':unittest.main()
