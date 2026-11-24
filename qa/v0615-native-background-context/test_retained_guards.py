from pathlib import Path
import sys, unittest
Q = Path(__file__).resolve().parent
sys.path[:0] = [str(Q.parent / 'v0614-stable-geometry')]
import numpy as np
from retained_guards import guard_surfaces, role_digest


class RetainedGuards(unittest.TestCase):
    def fixture(self):
        fields = dict(models=[{'accepted': True}], training_points=[[0, 0], [100, 0], [100, 100], [0, 100]],
                      training_labels=[0, 0, 0, 0], hulls=[[[0, 0], [100, 0], [100, 100], [0, 100]]])
        m = dict(src=np.array([[10, 10], [20, 20]], np.float32), ref=np.array([[10, 10], [22, 20]], np.float32),
                 reverse_src=np.array([[10, 10], [20, 20]], np.float32), reverse_ref=np.array([[10, 10], [22, 20]], np.float32), cycles=np.zeros(2))
        return fields, m

    def test_unassigned_raw_match_cannot_be_added_as_a_new_original_validation_rule(self):
        f, m = self.fixture(); roles = [{'discovery_indices': [0], 'holdout_indices': []}]
        row = guard_surfaces(f, m, roles, [0, 0], 'frozen', expected_roles_digest=role_digest(roles))[0]
        self.assertTrue(row['accepted']); self.assertEqual(row['unassigned_raw_matches_not_validation_truth'], [1])
        self.assertEqual(row['entire_original_discovery_and_holdout_indices_retained'], [0])

    def test_single_designated_hard_holdout_rejects_whole_surface(self):
        f, m = self.fixture(); roles = [{'discovery_indices': [0], 'holdout_indices': [1]}]
        row = guard_surfaces(f, m, roles, [0, 0], 'frozen', expected_roles_digest=role_digest(roles))[0]
        self.assertFalse(row['accepted']); self.assertEqual(row['bad_original_indices'], [1])
        self.assertEqual(row['entire_original_discovery_and_holdout_indices_retained'], [0, 1])

    def test_omitting_a_hard_point_changes_frozen_contract_and_is_rejected(self):
        f, m = self.fixture(); roles = [{'discovery_indices': [0], 'holdout_indices': [1]}]; expected = role_digest(roles)
        roles[0]['holdout_indices'] = []
        with self.assertRaisesRegex(ValueError, 'frozen validation role assignment changed'):
            guard_surfaces(f, m, roles, [0, 0], 'frozen', expected_roles_digest=expected)


if __name__ == '__main__':
    unittest.main()
