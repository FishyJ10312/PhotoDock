"""Separate correspondence, visibility, conditional source roles and real joins."""
from pathlib import Path
import argparse, json, shutil, sys
Q=Path(__file__).resolve().parent;W=Q.parents[1];PARENT=Q.parent/'v0615-native-background-context'
PRIOR=Q.parent/'v0614-stable-geometry';OLD=Q.parent/'v0613-shared-surfaces'
sys.path[:0]=[str(Q),str(PRIOR),str(OLD),str(PARENT),str(W)]
import numpy as np
from PIL import Image
from verify_parent import verify
from brush_mask import rasterize_frame
from imaging import warp_exclusion_mask

parser=argparse.ArgumentParser();parser.add_argument('--minimum',type=Path);parser.add_argument('--output',type=Path);args=parser.parse_args()
minimum_path=args.minimum.resolve() if args.minimum else Q/'real-minimum'
dest=args.output.resolve() if args.output else Q/'gap-audit'
assert minimum_path.is_relative_to(Q) and dest.is_relative_to(Q)
before=verify();minimum=json.loads((minimum_path/'result.json').read_text())
assert minimum['input_contract']==before and all(r['qualified_original_domain_pixels']==0 for r in minimum['pairs'])
dest.mkdir(exist_ok=False)
labels=np.load(Q/'roles/labels.npy')[330:680,150:1000]
required=np.load(PRIOR/'verified-transport/b/required.npy',mmap_mode='r')[23]
domain=np.load(PRIOR/'exact-selection/b/domain.npy');support=np.load(PRIOR/'exact-selection/b/support.npy',mmap_mode='r')[23]
donors=np.load(PRIOR/'final-sampling/actual-donors.npy',mmap_mode='r')[23]
allowed=np.load(PRIOR/'verified-transport/b/eligible.npy',mmap_mode='r')[23]
must=required&domain;missing=must&(support<0)
fg0=np.load(PARENT/'initial-context/ref0-anchor-exclusion.npy')
assert (int(must.sum()),int(missing.sum()),int((must&allowed&~donors).sum()))==(43208,33136,3024)
meta=json.loads((W/'qa/v0607-cohort-continuity/cache/b/meta.json').read_text());x,y,r,b=meta['box']
known=np.load(W/'qa/v0611-evidence-contract/visibility-candidate/b/completed-background-visible.npy',mmap_mode='r')
prior_eligible=np.load(W/'qa/v0610-instance-ownership/whole-instance-candidate/b/eligible.npy',mmap_mode='r')
unknown=np.load(OLD/'probe/b/unknown-shadow-proposals.npy',mmap_mode='r')
legacy=W/'qa/v0608-region-cohorts/composed-pinned/b';params=json.loads((legacy/'request.json').read_text());brush=params['remove_brush']
conditional=np.zeros_like(known,dtype=bool)
# Existing classification diagnostics only. Transporting these masks with the
# frozen old base does not replay or authorize any new RGB outside old support.
for i in range(24):
    asset=params['ids'][i]
    a=np.array(Image.open(legacy/'library/brush-tracks'/brush['tracking']['id']/(asset+'.mask.png')))>0
    a=rasterize_frame(brush,asset,a.shape,base=a)
    matrix=meta['recipe']['transforms'][i]
    native_fg=warp_exclusion_mask(a,None if matrix is None else np.asarray(matrix),a.shape)[y:b,x:r]
    conditional[i]=known[i]&prior_eligible[i]&~unknown[i]&~native_fg
count=conditional.sum(0,dtype=np.int16)
definition=json.loads((Q/'background-roles-before-real.json').read_text())
role_names={int(p['id']):p['name'] for p in definition['roles']};role_names[0]='unlabeled_or_content_boundary'
role_rows=[]
for role in sorted(role_names):
    part=must&(labels==role)
    role_rows.append({'role_id':role,'role':role_names[role],'required_pixels':int(part.sum()),
                     'missing_geometry':int((part&missing).sum()),
                     'missing_geometry_under_original_ref0_foreground':int((part&missing&fg0).sum()),
                     'source23_existing_candidate_background_role':int((part&conditional[23]).sum()),
                     'three_existing_candidate_background_roles':int((part&(count>=3)).sum()),
                     'candidate_role_not_independent_no_person_no_shadow_truth':True})
np.save(dest/'source-candidate-count-diagnostic-not-authorized.npy',count)
np.save(dest/'source23-candidate-role-diagnostic-not-authorized.npy',conditional[23])
prior=json.loads((PARENT/'complete-scene/result.json').read_text())
assert prior['all_original_53_scopes_checked'] and len(prior['all_scope_rows'])==53
scope_rows=[]
for row in prior['all_scope_rows']:
    mask=np.load(PRIOR/'exact-selection'/row['scene']/f"scope-{row['index']:02d}.npy")
    assert int(mask.sum())==row['original_scope_pixels']
    scope_rows.append({'scene':row['scene'],'index':row['index'],'source':row['source'],
                       'original_scope_pixels':int(mask.sum()),'world_box':row['world_box'],
                       'all_old_geometry_and_RGB_paths_retained':True,'new_sampling_candidate_pixels':0,
                       'prior_actual_full_join_retained':row['actual_retained_export_join'],
                       'no_new_complete_body_or_shadow_success':True})
finals=[]
for key in 'ab':
    original=PARENT/'complete-scene'/key/'after-whole-candidate-rejected.png'
    target=dest/(key+'-final-retains-prior.png');shutil.copyfile(original,target)
    assert target.read_bytes()==original.read_bytes()
    finals.append({'scene':key,'RGB_and_PNG_bit_exact_prior':True,'source_selection_unchanged':True})
assert before==verify()
report={'input_contract_before_after_equal':True,'input_contract':before,
        'minimum_direct_bridge_hypothesis_failed_not_all_possible_multihop_routes_tested':True,
        'did_not_expand_failed_minimum_to_repetitive_92_pair_runs':True,
        'correspondence':{'required_source23_pixels':43208,'retained_missing_geometry_pixels':33136,
                          'new_qualified_original_domain_pixels':0,
                          'new_colour_sampling_or_reclassification_performed':False},
        'visibility':{'missing_geometry_occluded_by_original_main0':int((missing&fg0).sum()),
                      'known_occlusion_not_counted_as_foliage_or_light_change':True,'content_role_breakdown':role_rows},
        'source_purity':{'existing_candidate_source23_background_pixels':int((must&conditional[23]).sum()),
                         'existing_candidate_three_view_pixels':int((must&(count>=3)).sum()),
                         'required_pixels_failing_even_conditional_source23_role':int((must&~conditional[23]).sum()),
                         'required_pixels_failing_even_three_conditional_roles':int((must&(count<3)).sum()),
                         'independent_complete_shadow_truth_missing':True,
                         'per_patch_gain_is_not_evidence_of_no_shadow_RGB':True,
                         'old_RGB_eligible_but_missing_three_source_graph_pixels':3024},
        'seams':{'original_actual_full_ROI_maximum_codes':{s['scene']:s['whole_ROI_actual_join']['maximum_join_codes'] for s in prior['scenes']},
                 'original_limit_codes':2,'not_relabelled_as_improved_by_method_control_pass':True},
        'all_53_original_scopes_retained_and_rechecked':scope_rows,
        'all_26_fixed_windows_source_and_RGB_unchanged':prior['fixed_windows'],
        'finals':finals,'independent_no_shadow_colour_not_inferred_from_existing_model_proposals':True,
        'runtime_not_updated':True,'no_blur_feather_colour_correction_generated_or_private_RGB':True}
(dest/'result.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({k:v for k,v in report.items() if k in ['correspondence','visibility','source_purity','seams']},indent=2))
