"""Recheck saved native cycles, no re-matching, no fitting, no RGB replay."""
from pathlib import Path
import copy,json,shutil,sys
Q=Path(__file__).resolve().parent;W=Q.parents[1];PARENT=Q.parent/'v0616-visible-background-surfaces';PRIOR=Q.parent/'v0614-stable-geometry'
sys.path.insert(0,str(Q))
import numpy as np
from verify_inputs import verify,sha
from path_certificate import certify

before=verify();real=json.loads((Q/'real/result.json').read_text())
assert real['input_contract']==before and not real['budget_exhausted']
assert real['all_six_declared_edges_measured'] and real['all_two_declared_paths_measured']
prepared=json.loads((Q/'prepared/bindings-before-real.json').read_text())
for name,expected in prepared['current_method_sha256'].items():
    assert sha(Q/'first-measurement-source'/name)==expected
dest=Q/'final-audit';dest.mkdir(exist_ok=False);rows=[];trace_hashes={}
for index,path in enumerate(real['paths']):
    file=Q/'real'/f'path-{index:02d}'/'native-traces.npz';digest=sha(file);trace_hashes[str(file.relative_to(Q))]=digest
    with np.load(file) as source:a={k:source[k] for k in source.files}
    prepared_cohort=json.loads((Q/'prepared'/f'path-{index:02d}-cohort.json').read_text())
    assert a['fixed_query_ids'].tolist()==prepared_cohort['fixed_reference_query_ids']
    components=[]
    for row in path['components']:
        updated=copy.deepcopy(row);trace=updated['trace']
        positions=np.flatnonzero(np.isin(a['fixed_query_ids'],trace['fixed_query_ids']))
        assert a['fixed_query_ids'][positions].tolist()==trace['fixed_query_ids']
        complete=bool(len(positions)) and bool(a['all_observed_flags'][positions].all())
        trace['sum_measured_hop_cycle_maxima_px']=float(a['hop_native_cycles'][:,positions].max(axis=1).sum()) if complete else None
        trace['hop_native_cycle_maxima_px']=a['hop_native_cycles'][:,positions].max(axis=1).tolist() if complete else None
        policy=certify(updated['edges'],trace,material_identity_verified=trace['role_id']==1)
        assert not policy['accepted_geometry'], 'A stricter cycle check cannot create new acceptance'
        updated['original_first_policy_retained']=updated['certificate']
        updated['certificate']=policy;components.append(updated)
    rows.append({'index':index,'path':path['path'],'components':components,
                 'fixed_native_trace_arrays_SHA256':digest,'no_remeasurement_refit_or_query_filtering':True})
    assert sha(file)==digest
prior=json.loads((PARENT/'gap-audit-converged/result.json').read_text())
scope_rows=[]
for row in prior['all_53_original_scopes_retained_and_rechecked']:
    mask=PRIOR/'exact-selection'/row['scene']/f"scope-{row['index']:02d}.npy"
    assert int(np.load(mask).sum())==row['original_scope_pixels']
    scope_rows.append({'scene':row['scene'],'index':row['index'],'source':row['source'],'world_box':row['world_box'],
                       'original_scope_pixels':row['original_scope_pixels'],'frozen_scope_SHA256':sha(mask),
                       'old_geometry_and_colour_weights_unchanged':True,'new_adopted_sampling_pixels':0})
assert len(scope_rows)==53
for key in 'ab':
    original=PARENT/'gap-audit-converged'/(key+'-final-retains-prior.png')
    final=dest/(key+'-final-retains-prior.png');shutil.copyfile(original,final)
    assert sha(original)==sha(final)
assert before==verify()
report={'input_contract_before_after_equal':True,'input_contract':before,'finite_paths':rows,
        'all_original_53_scopes':scope_rows,'all_original_26_windows':prior['all_26_fixed_windows_source_and_RGB_unchanged'],
        'qualified_new_geometry_target_pixels':real['new_required_missing_geometry_pixels'],
        'qualified_new_colour_sampling_support_pixels':0,'independent_source_purity_not_inferred_from_geometric_paths':True,
        'RGB_mask_replay_or_output_colour_change_performed':False,
        'known_source23_candidate_three_views':prior['source_purity']['existing_candidate_three_view_pixels'],
        'same_actual_seams_reused_because_exports_and_weights_unchanged':prior['seams']['original_actual_full_ROI_maximum_codes'],
        'complete_body_shadow_and_join_quality_passed':False,
        'additional_cycle_check_matches_original_predeclared_point_three_gate':True,
        'no_repeated_matching_or_new_paths_after_failure':True,'native_trace_payload_SHA256':trace_hashes,
        'basic_beta_still_not_user_approved_scope_reduction_or_publication':True}
(dest/'result.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'new_geometry':report['qualified_new_geometry_target_pixels'],'new_sampling':0,'paths':[
    {'path':r['path'],'components':[{k:t['trace'].get(k) for k in ['component_id','predeclared_visible_queries','measured_queries','sum_measured_hop_cycle_maxima_px']} for t in r['components']]} for r in rows],
    'all_original_scopes':len(scope_rows),'no_new_matching_RGB_or_masks':True},indent=2))
