import unittest
import cv2
import numpy as np
from stable_support import label_points


class StableSupport(unittest.TestCase):
    def fixture(self, count=5):
        training = np.array([[40, 40]] * count + [[0, 0], [80, 0], [80, 80], [0, 80]], np.float32)
        labels = np.zeros(len(training), int); labels[count - 1] = 1
        hull = np.array([[0, 0], [80, 0], [80, 80], [0, 80]], np.float32).reshape(-1, 1, 2)
        return training, labels, [hull, hull]

    def test_all_five_ties_with_conflicting_label_always_remain_unknown(self):
        a, labels, hulls = self.fixture()
        for seed in range(20):
            cv2.setRNGSeed(seed)
            np.testing.assert_array_equal(label_points([[40, 40]], a, labels, hulls), [-1])

    def test_tie_search_expands_past_initial_eight_neighbours(self):
        a, labels, hulls = self.fixture(33)
        for seed in range(8):
            cv2.setRNGSeed(seed)
            np.testing.assert_array_equal(label_points([[40, 40]], a, labels, hulls), [-1])

    def test_off_anchor_dense_ties_cannot_close_an_approximate_query(self):
        a = np.random.default_rng(2026).integers(0, 100, (100, 2)).astype(np.float32)
        a[:33] = [40, 40]; labels = np.zeros(100, int); labels[32] = 1
        hull = np.array([[0, 0], [100, 0], [100, 100], [0, 100]], np.float32).reshape(-1, 1, 2)
        self.assertEqual(int((np.sum((a - [50, 30]) ** 2, axis=1) <= 200).sum()), 35)
        for seed in [0, 6, 9, 15]:
            cv2.setRNGSeed(seed)
            np.testing.assert_array_equal(label_points([[50, 30]], a, labels, [hull, hull]), [-1])

    def test_same_surface_duplicate_anchors_are_usable_without_extrapolation(self):
        a, labels, hulls = self.fixture(33); labels[:] = 0
        original = a.copy()
        for seed in range(8):
            cv2.setRNGSeed(seed)
            np.testing.assert_array_equal(label_points([[40, 40], [100, 100]], a, labels, hulls), [0, -1])
        np.testing.assert_array_equal(a, original)
