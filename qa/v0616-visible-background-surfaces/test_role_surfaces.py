from pathlib import Path
import copy, sys, unittest
Q = Path(__file__).resolve().parent
sys.path[:0] = [str(Q.parent / 'v0614-stable-geometry'), str(Q.parent / 'v0613-shared-surfaces'), str(Q.parent / 'v0615-native-background-context')]
import numpy as np
from control_fixtures import fixtures
from photometric_observations import measurements_at_frozen_pose
from role_surfaces import point_roles, qualify_role_surfaces, guard_frozen_roles
from retained_guards import role_digest

DEFINITION = {'roles': [{'id': 1, 'name': 'fixed_content', 'geometry_hypothesis': True},
                        {'id': 4, 'name': 'water', 'geometry_hypothesis': False}]}


class RoleSurfacesTest(unittest.TestCase):
    def test_center_roles_do_not_spread_to_unrelated_material(self):
        labels = np.ones((96, 96), np.int16); labels[20:40, 20:40] = 4
        roles = point_roles(labels, np.array([[60, 60], [30, 30], [-1, 40]], np.float32), margin=0)
        np.testing.assert_array_equal(roles, [1, 4, 0])

    def test_old_bad_point_keeps_identity_and_rejects_entire_role(self):
        labels = np.ones((96, 96), np.int16); labels[20:40, 20:40] = 4
        p = np.array([[60, 60]], np.float32)
        m = {'src': p.copy(), 'ref': p + [1, 0], 'reverse_src': p.copy(), 'reverse_ref': p.copy(), 'cycles': np.zeros(1)}
        frozen = [{'discovery_indices': [0], 'holdout_indices': []}]
        fields = {'models': [{'observation_role_id': 1}]}
        row = guard_frozen_roles(fields, m, frozen, [0, 0], labels, expected_roles_digest=role_digest(frozen))[0]
        self.assertEqual(row['bad_old_indices'], [0]); self.assertFalse(row['accepted'])
        self.assertEqual(row['all_old_designated_indices_retained'], [0])

    def test_one_pixel_real_motion_does_not_pass_identity_geometry(self):
        case = fixtures()[3]; m, audit = measurements_at_frozen_pose(case['reference'], case['source'])
        r = qualify_role_surfaces(m, np.ones(len(case['reference']['points']), np.int16), DEFINITION, case['reference']['gray'].shape, query_status=audit['query_status'])
        self.assertFalse(r['accepted'])
        self.assertEqual(len(r['models'][0]['discovery_indices']) + len(r['models'][0]['holdout_indices']), len(m['src']))

    def test_single_bad_holdout_not_dropped_from_whole_surface(self):
        case = fixtures()[0]; m, audit = measurements_at_frozen_pose(case['reference'], case['source'])
        roles = np.ones(len(case['reference']['points']), np.int16)
        good = qualify_role_surfaces(m, roles, DEFINITION, case['reference']['gray'].shape, query_status=audit['query_status']); self.assertTrue(good['accepted'])
        bad = copy.deepcopy(m); i = good['models'][0]['holdout_indices'][0]; bad['ref'][i, 0] += .75
        failed = qualify_role_surfaces(bad, roles, DEFINITION, case['reference']['gray'].shape, query_status=audit['query_status'])
        self.assertFalse(failed['accepted']); self.assertIn(i, failed['models'][0]['holdout_indices'])
        self.assertEqual(good['models'][0]['holdout_indices'], failed['models'][0]['holdout_indices'])

    def test_water_remains_reported_background_unknown_never_a_rigid_plane(self):
        case = fixtures()[0]; m, audit = measurements_at_frozen_pose(case['reference'], case['source'])
        r = qualify_role_surfaces(m, np.full(len(case['reference']['points']), 4, np.int16), DEFINITION, case['reference']['gray'].shape, query_status=audit['query_status'])
        self.assertEqual(r['models'], [])
        self.assertEqual(len(r['unlabeled_or_flowing_queries_reported_unknown_not_foreground']), len(m['src']))

    def test_lost_visible_queries_cannot_make_whole_role_pass(self):
        case = fixtures()[0]; m, audit = measurements_at_frozen_pose(case['reference'], case['source'])
        audit['query_status'][1] = 'cycle_unreliable'
        incomplete = {k: np.delete(v, 1, axis=0) for k, v in m.items()}
        r = qualify_role_surfaces(incomplete, np.ones(len(audit['query_status']), np.int16), DEFINITION, case['reference']['gray'].shape, query_status=audit['query_status'])
        self.assertFalse(r['accepted'])
        self.assertEqual(r['models'][0]['unmeasured_independently_observable_query_ids'], [1])


if __name__ == '__main__':
    unittest.main()
