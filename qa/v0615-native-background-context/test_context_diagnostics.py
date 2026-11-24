import unittest
import numpy as np
from context_diagnostics import photometry, point_motion


class ContextDiagnostics(unittest.TestCase):
    def test_subject_occlusion_is_not_counted_as_foliage_or_illumination_change(self):
        a = np.full((64, 64), 80, np.uint8); b = a.copy(); b[20:40, 20:40] = 220
        av = np.ones_like(a, bool); bv = av.copy(); bv[20:40, 20:40] = False
        original = b.copy(); result = photometry(a, b, av, bv, [0, 0, 64, 64])
        self.assertEqual(result['raw_gray_MAE'], 0); self.assertEqual(result['co_visible_pixels'], 3696)
        np.testing.assert_array_equal(b, original)

    def test_light_change_can_be_explained_on_untouched_spatial_pixels_without_edit(self):
        a = np.random.default_rng(6151).integers(35, 180, (80, 96)).astype(float)
        b = a * 1.05 + 3; old = b.copy(); visible = np.ones(a.shape, bool)
        result = photometry(a, b, visible, visible, [0, 0, 96, 80])
        self.assertGreater(result['raw_holdout_MAE'], 3)
        self.assertLess(result['fitted_holdout_MAE'], 1e-10)
        np.testing.assert_array_equal(b, old)

    def test_all_motion_points_including_bad_tail_remain_reported(self):
        reference = np.array([[5, 5], [7, 7], [9, 9]], float)
        src = reference + np.array([[.1, 0], [.1, 0], [2, 0]])
        result = point_motion({'src': src, 'ref': reference}, [0, 0, 20, 20])
        self.assertEqual(result['all_measured_control_points'], 3); self.assertEqual(result['maximum_length'], 2)


if __name__ == '__main__':
    unittest.main()
