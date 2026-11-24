from pathlib import Path
import sys, tempfile, unittest
sys.path[:0] = [str(Path(__file__).resolve().parent.parent / 'v0613-shared-surfaces')]
import numpy as np
from sampling_transport import transport, store_sampling
from shared_surfaces import colour_mean


class SamplingTransport(unittest.TestCase):
    def fixture(self):
        rgb = np.arange(32 * 48 * 3, dtype=np.float32).reshape(32, 48, 3) / (32 * 48 * 3)
        fg = np.zeros((32, 48), bool); fg[10, 14] = True
        keep = np.zeros_like(fg); keep[10, 20] = True
        roi = [4, 4, 40, 28]; known = np.ones((24, 36), bool); scope = known.copy()
        return rgb, fg, keep, roi, known, scope

    def test_manual_keep_is_a_required_contribution_not_a_false_exclusion(self):
        rgb, fg, keep, roi, known, scope = self.fixture(); before = rgb.copy()
        result = transport(rgb, fg, keep, np.eye(3), np.eye(3), roi, known, scope, 'original', rgb[4:28, 4:40])
        self.assertTrue(result['manual-keep'][6, 16]); self.assertTrue(result['eligible'][6, 16])
        d = np.zeros_like(known); d[6, 16] = True
        p = np.repeat(result['rgb'][None], 3, 0); e = np.repeat(result['eligible'][None], 3, 0)
        required = np.repeat(result['manual-keep'][None], 3, 0)
        out = colour_mean(p, e, d, result['rgb'], required=required)
        self.assertTrue(out['accepted'])
        np.testing.assert_array_equal(rgb, before)

    def test_new_geometry_transports_rgb_both_masks_and_unknown_separately(self):
        rgb, fg, keep, roi, known, scope = self.fixture()
        delta = np.array([[1, 0, 1], [0, 1, 0]], float)
        result = transport(rgb, fg, keep, np.eye(3), delta, roi, known, scope, 'candidate', rgb[4:28, 4:40])
        np.testing.assert_array_equal(result['rgb'][6, 16], rgb[10, 19])
        self.assertTrue(result['excluded'][6, 11]); self.assertTrue(result['manual-keep'][6, 17])
        self.assertFalse(result['known-background'][5, 0]); self.assertFalse(result['eligible'][5, 0])
        self.assertFalse(result['excluded'][5, 0], 'Unknown sampling must not become foreground classification')

    def test_scope_and_known_background_are_both_bound_and_tamper_rejected(self):
        rgb, fg, keep, roi, known, scope = self.fixture()
        binding = dict(source_id='s', source_sha256='original', reference_id='r', base_matrix=np.eye(3).tolist(), delta_matrix=np.eye(3).tolist())
        with tempfile.TemporaryDirectory() as root:
            a = transport(rgb, fg, keep, np.eye(3), np.eye(3), roi, known, scope, 'original', rgb[4:28, 4:40])
            first, _ = store_sampling(root, a, binding)
            changed = known.copy(); changed[0, 0] = False
            b = transport(rgb, fg, keep, np.eye(3), np.eye(3), roi, changed, scope, 'original', rgb[4:28, 4:40])
            second, _ = store_sampling(root, b, binding); self.assertNotEqual(first, second)
            np.save(second / 'known-background.npy', known)
            with self.assertRaisesRegex(ValueError, 'sampling authorization cache payload changed'):
                store_sampling(root, b, binding)

    def test_rejected_eligibility_publishes_no_cache(self):
        rgb, fg, keep, roi, known, scope = self.fixture()
        binding = dict(source_id='s', source_sha256='original', reference_id='r', base_matrix=np.eye(3).tolist(), delta_matrix=np.eye(3).tolist())
        result = transport(rgb, fg, keep, np.eye(3), np.eye(3), roi, known, scope, 'original', rgb[4:28, 4:40])
        result['eligible'][6, 10] = True  # This exact source pixel is foreground.
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(ValueError, 'eligibility'):
                store_sampling(root, result, binding)
            self.assertEqual(list(Path(root).iterdir()), [], 'Rejected payload must not publish a cache entry')

    def test_claimed_geometry_must_match_actual_rgb_and_mask_transport(self):
        rgb, fg, keep, roi, known, scope = self.fixture()
        binding = dict(source_id='s', source_sha256='original', reference_id='r', base_matrix=np.eye(3).tolist(),
                       delta_matrix=[[1, 0, 1], [0, 1, 0]])
        result = transport(rgb, fg, keep, np.eye(3), np.eye(3), roi, known, scope, 'original', rgb[4:28, 4:40])
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(ValueError, 'geometry'):
                store_sampling(root, result, binding)
            self.assertEqual(list(Path(root).iterdir()), [])


if __name__ == '__main__':
    unittest.main()
