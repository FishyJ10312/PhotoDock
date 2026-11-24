"""Conservative native multi-hop proof; no cancellation or missing-anchor pass."""
import math


def certify(edges, trace, *, material_identity_verified):
    reasons=[]
    if not edges:reasons.append('no_path_edges')
    if not material_identity_verified:reasons.append('same_physical_material_identity_unverified')
    if any(not row['whole_role_accepted'] for row in edges):reasons.append('complete_edge_role_or_old_challenge_failed')
    values=[row['maximum_complete_geometry_error_px'] for row in edges]
    bound=sum(values) if values and all(v is not None and math.isfinite(v) for v in values) else None
    if bound is None or bound>.5:reasons.append('cumulative_correspondence_bound_exceeds_half_pixel_or_unknown')
    cycles=[row['maximum_observed_cycle_px'] for row in edges]
    cycle_bound=sum(cycles) if cycles and all(v is not None and math.isfinite(v) for v in cycles) else None
    if cycle_bound is None or cycle_bound>.3:reasons.append('cumulative_native_cycle_bound_exceeds_point_three_or_unknown')
    if not trace['same_component_two_dimensional_discovery_and_holdout']:reasons.append('same_component_complete_spatial_evidence_missing')
    if trace['measured_queries']!=trace['predeclared_visible_queries']:reasons.append('fixed_native_path_query_unresolved')
    if trace['predeclared_visible_queries']==0:reasons.append('no_real_path_observation')
    for name,limit in [('maximum_terminal_displacement_px',.5),('maximum_walk_length_bound_px',.5),
                       ('maximum_reverse_closure_px',.3),('maximum_direct_native_closure_px',.3),
                       ('maximum_measured_hop_cycle_px',.3),('sum_measured_hop_cycle_maxima_px',.3)]:
        value=trace.get(name)
        if value is None or not math.isfinite(value) or value>limit:reasons.append(name+'_failed_or_unknown')
    return {'accepted_geometry':not reasons,'reasons':reasons,
            'cumulative_correspondence_upper_bound_px':bound,'cumulative_observed_cycle_upper_bound_px':cycle_bound,
            'native_closure_required_not_inverse_matrix_proof':True,
            'independent_no_person_no_shadow_colour_not_certified':True,
            'generated_RGB_or_colour_authorization_returned':False}
