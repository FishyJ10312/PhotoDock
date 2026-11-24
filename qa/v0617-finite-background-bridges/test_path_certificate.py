import copy,unittest
from path_certificate import certify


def good():
    edges=[{'whole_role_accepted':True,'maximum_complete_geometry_error_px':.08,'maximum_observed_cycle_px':.02} for _ in range(3)]
    trace={'same_component_two_dimensional_discovery_and_holdout':True,'measured_queries':24,'predeclared_visible_queries':24,
           'maximum_terminal_displacement_px':.12,'maximum_walk_length_bound_px':.2,'maximum_reverse_closure_px':.03,
           'maximum_direct_native_closure_px':.04,'maximum_measured_hop_cycle_px':.03,'sum_measured_hop_cycle_maxima_px':.06}
    return edges,trace


class PathCertificateTest(unittest.TestCase):
    def test_measured_small_path_passes_geometry_only_not_colour(self):
        e,t=good();r=certify(e,t,material_identity_verified=True)
        self.assertTrue(r['accepted_geometry']);self.assertTrue(r['independent_no_person_no_shadow_colour_not_certified'])

    def test_signed_cancellation_does_not_hide_accumulated_error(self):
        e,t=good();e[0]['maximum_complete_geometry_error_px']=.3;e[1]['maximum_complete_geometry_error_px']=.3
        t['maximum_terminal_displacement_px']=0
        self.assertFalse(certify(e,t,material_identity_verified=True)['accepted_geometry'])

    def test_inverse_model_cycle_does_not_override_bad_native_closure(self):
        e,t=good();t['maximum_reverse_closure_px']=.31
        self.assertFalse(certify(e,t,material_identity_verified=True)['accepted_geometry'])

    def test_one_lost_fixed_anchor_cannot_pass_remaining_cohort(self):
        e,t=good();t['measured_queries']=23
        self.assertFalse(certify(e,t,material_identity_verified=True)['accepted_geometry'])

    def test_mixed_material_label_is_not_physical_surface_identity(self):
        e,t=good();self.assertFalse(certify(e,t,material_identity_verified=False)['accepted_geometry'])

    def test_actual_path_cycle_accumulation_not_hidden_by_optimistic_edge_metadata(self):
        e,t=good();t['maximum_measured_hop_cycle_px']=.2;t['sum_measured_hop_cycle_maxima_px']=.6
        self.assertFalse(certify(e,t,material_identity_verified=True)['accepted_geometry'])


if __name__=='__main__':unittest.main()
