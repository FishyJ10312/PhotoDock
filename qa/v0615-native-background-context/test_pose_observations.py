"""Native observation tests: frozen pose is a prior, never forced truth."""
import unittest
import cv2
import numpy as np
from pose_observations import measurements_at_frozen_pose


def scene(seed=615):
    rng = np.random.default_rng(seed)
    gray = rng.integers(10, 245, (192, 256), dtype=np.uint8)
    points = np.array([[x, y] for y in range(24, 170, 16) for x in range(24, 234, 16)], np.float32)
    return {'gray': gray, 'points': points, 'visible': np.ones(gray.shape, bool)}


class PoseObservationsTest(unittest.TestCase):
    def test_exact_repeated_texture_preserves_identity_and_input(self):
        a = scene(); a['gray'][:, 128:] = a['gray'][:, :128]
        before = {k: v.copy() for k, v in a.items()}
        m, audit = measurements_at_frozen_pose(a, a)
        self.assertEqual(audit['measured'], len(a['points']))
        self.assertEqual(audit['query_status_counts']['measured'], len(a['points']))
        np.testing.assert_array_equal(m['src'], m['ref'])
        np.testing.assert_array_equal(m['reverse_src'], m['reverse_ref'])
        for k in before:
            np.testing.assert_array_equal(before[k], a[k])

    def test_occluded_expected_patch_is_not_matched_to_a_distant_copy(self):
        a = scene(); b = {k: v.copy() for k, v in a.items()}
        b['visible'][60:125, 65:145] = False
        m, audit = measurements_at_frozen_pose(a, b)
        statuses = np.array(audit['query_status'])
        occluded = (a['points'][:, 0] >= 65) & (a['points'][:, 0] < 145) & (a['points'][:, 1] >= 60) & (a['points'][:, 1] < 125)
        self.assertTrue(occluded.any())
        self.assertTrue(np.all(statuses[occluded] == 'source_patch_unobservable'))
        self.assertFalse(np.isin(np.flatnonzero(occluded), m['reference_indices']).any())
        self.assertEqual(sum(audit['query_status_counts'].values()), len(a['points']))

    def test_real_one_pixel_motion_is_measured_not_forced_to_pose(self):
        a = scene(); b = {k: v.copy() for k, v in a.items()}
        b['gray'] = cv2.warpAffine(a['gray'], np.array([[1, 0, 1], [0, 1, 0]], float), (256, 192))
        m, audit = measurements_at_frozen_pose(a, b)
        self.assertGreater(audit['measured'], 50)
        actual = m['reverse_src'] - m['reverse_ref']
        self.assertAlmostEqual(float(np.median(actual[:, 0])), 1., places=1)
        error = np.maximum(np.linalg.norm(m['src'] - m['ref'], axis=1), np.linalg.norm(actual, axis=1))
        self.assertGreater(float(np.median(error)), .9)
        self.assertTrue((error > .5).any())

    def test_empty_reference_is_explicit(self):
        a = scene(); a['points'] = np.empty((0, 2), np.float32)
        m, audit = measurements_at_frozen_pose(a, a)
        self.assertEqual(audit['measured'], 0)
        self.assertEqual(m['src'].shape, (0, 2))
        self.assertEqual(audit['query_status'], [])


if __name__ == '__main__':
    unittest.main()
