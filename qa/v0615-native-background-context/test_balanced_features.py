from pathlib import Path
import sys, unittest
sys.path[:0] = [str(Path(__file__).resolve().parent.parent / 'v0613-shared-surfaces')]
import numpy as np
from balanced_features import combine_observations


class BalancedFeatures(unittest.TestCase):
    def test_outside_budget_never_replaces_or_reorders_cropped_anchor_evidence(self):
        full = dict(points=np.array([[2, 2], [22, 22], [80, 80]], np.float32),
                    descriptors=np.arange(12, dtype=np.float32).reshape(3, 4), footprints=np.array([4, 5, 6]),
                    gray=np.zeros((100, 100), np.uint8), visible=np.ones((100, 100), bool))
        crop = dict(points=np.array([[3, 4], [6, 7]], np.float32),
                    descriptors=np.arange(8, dtype=np.float32).reshape(2, 4) + 50, footprints=np.array([8, 9]))
        before = crop['descriptors'].copy()
        joined = combine_observations(full, crop, [20, 20, 40, 40])
        np.testing.assert_array_equal(joined['points'], [[23, 24], [26, 27], [2, 2], [80, 80]])
        np.testing.assert_array_equal(joined['descriptors'][:2], before)
        np.testing.assert_array_equal(crop['descriptors'], before)
        np.testing.assert_array_equal(joined['stream'], [0, 0, 1, 1])


if __name__ == '__main__':
    unittest.main()
