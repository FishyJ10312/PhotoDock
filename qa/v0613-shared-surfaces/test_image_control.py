import unittest,numpy as np
from image_control import run

class NativeImageControlTests(unittest.TestCase):
    def test_complete_flat_occluded_region_uses_three_measured_source_planes(self):
        result,reports,domain,truth,baseline,allowed,rgb,fg=run()
        self.assertTrue(all(m.any() for m in fg),'no empty input frame')
        for row in reports:
            self.assertTrue(row['fields']['accepted'],str([(m.get('reason'),m.get('maximum_holdout_px')) for m in row['fields'].get('models',[])]))
            self.assertEqual(row['supported_target'],row['target_pixels'])
        self.assertTrue(result['accepted'],result['reason'])
        self.assertTrue((allowed.sum(0)[domain]>=3).all())
        self.assertLess(float(np.abs(result['output'][domain]-truth[domain]).max()),1e-6)
        np.testing.assert_array_equal(result['output'][~domain],baseline[~domain])

if __name__=='__main__':unittest.main()
