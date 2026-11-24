import unittest
import numpy as np
from background_graph import shared_background_groups


def inputs():
    points = np.array([[10, 10], [20, 10], [30, 10], [10, 20], [20, 20], [30, 20]], np.float32)
    def record():
        return {'fields': {'models': [{'accepted': True, 'selection': 'original', 'discovery_reference_ids': list(range(6))}]}}
    return points, {i: record() for i in [0, 8, 9, 23]}, np.zeros((24, 5, 6), np.int16), np.ones((5, 6), bool)


class BackgroundGraphTest(unittest.TestCase):
    def test_verification_bridge_not_a_colour_donor(self):
        p, r, s, d = inputs()
        groups = shared_background_groups(23, p, r, s, d, [8, 9, 23])
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]['colour_sources'], [23, 8, 9])
        self.assertEqual(groups[0]['geometry_sources'], [0, 8, 9])

    def test_missing_bridge_or_missing_reference_colour_is_rejected(self):
        p, r, s, d = inputs(); del r[0]
        self.assertEqual(shared_background_groups(23, p, r, s, d, [8, 9, 23]), [])
        p, r, s, d = inputs()
        self.assertEqual(shared_background_groups(23, p, r, s, d, [8, 9]), [])

    def test_three_pairwise_matches_without_common_anchors_are_insufficient(self):
        p, r, s, d = inputs(); r[9]['fields']['models'][0]['discovery_reference_ids'] = [0, 1, 2]
        self.assertEqual(shared_background_groups(23, p, r, s, d, [8, 9, 23]), [])

    def test_no_extrapolation_outside_every_source_support(self):
        p, r, s, d = inputs(); s[0] = -1
        self.assertEqual(shared_background_groups(23, p, r, s, d, [8, 9, 23]), [])

    def test_main_reference_requires_three_actual_original_colour_sources(self):
        p, r, s, d = inputs()
        groups = shared_background_groups(0, p, r, s, d, [8, 9, 23])
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]['colour_sources'], [8, 9, 23])
        r[23]['fields']['models'][0]['selection'] = 'candidate'
        self.assertEqual(shared_background_groups(0, p, r, s, d, [8, 9, 23]), [])


if __name__ == '__main__':
    unittest.main()
