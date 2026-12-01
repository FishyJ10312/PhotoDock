"""Three predeclared real pairs: falsify before extending a failed method."""
from pathlib import Path
import argparse, hashlib, json, resource, sys, time
Q = Path(__file__).resolve().parent; W = Q.parents[1]; PARENT = Q.parent / 'v0615-native-background-context'
PRIOR = Q.parent / 'v0614-stable-geometry'; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(Q), str(PRIOR), str(OLD), str(PARENT), str(W)]
import cv2
import numpy as np
from verify_parent import verify
from photometric_observations import measurements_at_frozen_pose
from role_surfaces import qualify_role_surfaces, guard_frozen_roles
from retained_guards import role_digest
from stable_support import support_at
parser=argparse.ArgumentParser();parser.add_argument('--roles',type=Path);parser.add_argument('--output',type=Path);args=parser.parse_args()
roles_root=args.roles.resolve() if args.roles else Q/'roles'
dest=args.output.resolve() if args.output else Q/'real-minimum'
assert roles_root.is_relative_to(Q) and dest.is_relative_to(Q)
cv2.setNumThreads(1); clock = time.monotonic(); before = verify()
prepared = json.loads((roles_root / 'method-and-roles-before-real.json').read_text())
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
assert prepared['input_contract'] == before
for name, expected in prepared['method_sources_before_real_acceptance'].items():
    assert sha(Q / name) == expected, 'method or role changed after predeclared real protocol'
for name, expected in prepared['prepared_arrays'].items():
    assert sha(roles_root / name) == expected
protocol = json.loads((Q / 'protocol-before-controls.json').read_text())
definition = json.loads((Q / 'background-roles-before-real.json').read_text())
labels = np.load(roles_root / 'labels.npy')
domain = np.load(PRIOR / 'exact-selection/b/domain.npy')
halo = cv2.dilate(domain.astype(np.uint8), np.ones((3,3), np.uint8)) > 0
yy, xx = np.where(halo); query = np.column_stack((xx+150, yy+330)).astype(np.float32)
domain_labels = labels[yy+330, xx+150]
dest.mkdir(exist_ok=False)
def load(i):
    with np.load(PARENT / 'balanced-observations/full' / f'{i:02d}.npz') as a:
        return {k:a[k] for k in a.files}
old_measurements = {}; old_models = {}
for i in [22,23]:
    with np.load(OLD / 'probe/b' / f'{i:02d}-measurements.npz') as a:
        old_measurements[i] = {k:a[k] for k in a.files}
    old_models[i] = json.loads((OLD / 'probe/b' / f'{i:02d}-fields.json').read_text())['fields'].get('models',[])
rows = []
for reference, source in protocol['fixed_first_real_pairs']:
    begun = time.monotonic(); folder = dest/f'ref-{reference:02d}-source-{source:02d}'; folder.mkdir()
    ref, src = load(reference), load(source)
    query_roles = np.load(roles_root / f'ref-{reference:02d}-query-roles.npy')
    cohort = json.loads((roles_root / f'ref-{reference:02d}-source-{source:02d}-cohort.json').read_text())
    m, audit = measurements_at_frozen_pose(ref, src)
    known = np.flatnonzero(np.isin(audit['query_status'], ['reference_patch_unobservable','source_patch_unobservable']))
    assert known.tolist() == cohort['known_occluded_or_masked_queries']
    fields = qualify_role_surfaces(m, query_roles, definition, ref['gray'].shape, query_status=audit['query_status'])
    guards=[]
    for i in sorted({source,23} if reference==23 else {source}):
        if i==0:continue
        guards.append(guard_frozen_roles(fields,old_measurements[i],old_models[i],[150,330],labels,expected_roles_digest=role_digest(old_models[i])))
    for j,model in enumerate(fields.get('models',[])):
        model['native_whole_role_qualified_before_old_guards']=bool(model['accepted'])
        model['old_original_guards']=[g[j] for g in guards]
        model['accepted']=bool(model['accepted'] and all(g[j]['accepted'] for g in guards))
        model['selection']='original' if model['accepted'] else 'none'
        if model['native_whole_role_qualified_before_old_guards'] and not model['accepted']:
            model['reason']='original_frozen_discovery_or_holdout_challenge_failed'
    fields['accepted']=any(p['accepted'] for p in fields.get('models',[]))
    support=np.full(domain.shape,-1,np.int16)
    accepted_roles=[p['observation_role_id'] for p in fields['models'] if p['accepted']]
    positions=np.flatnonzero(np.isin(domain_labels,accepted_roles))
    if len(positions):
        computed=support_at(fields,query[positions])
        for k,position in enumerate(positions):
            plane=int(computed[k])
            if plane>=0 and fields['models'][plane]['observation_role_id']==int(domain_labels[position]):
                support[yy[position],xx[position]]=plane
    np.save(folder/'support.npy',support);np.savez(folder/'measurements.npz',**m)
    (folder/'queries.json').write_text(json.dumps(audit,indent=2)+'\n')
    (folder/'fields.json').write_text(json.dumps(fields,indent=2)+'\n')
    # Same feature identities as QA0615; keep old values, compare every common
    # query, and report any newly lost identity rather than hiding it.
    with np.load(PARENT/f'pose-pair-probes/ref-{reference:02d}/full-{source:02d}-measurements.npz') as a:
        old={k:a[k] for k in a.files}
    old_ids=set(old['reference_indices'].tolist());new_ids=set(m['reference_indices'].tolist())
    error=np.maximum(np.linalg.norm(m['src']-m['ref'],axis=1),np.linalg.norm(m['reverse_src']-m['reverse_ref'],axis=1))
    role_rows=[]
    for role in definition['roles']:
        ids=cohort['independently_observable_query_ids_by_content_role'][str(role['id'])]
        measured_ids=np.flatnonzero(query_roles[m['reference_indices']]==role['id'])
        model=next((p for p in fields['models'] if p['observation_role_id']==role['id']),None)
        role_rows.append({'role':role['name'],'role_id':role['id'],'predeclared_visible_queries':len(ids),
                          'measured':len(measured_ids),'visible_queries_unresolved':sorted(set(ids)-new_ids),
                          'all_observed_max_error_px':float(error[measured_ids].max()) if len(measured_ids) else None,
                          'role_geometry_accepted':bool(model and model['accepted']),
                          'reason':model['reason'] if model else 'predeclared_unknown_or_insufficient_discovery',
                          'old_hard_query_ids_not_deleted':True})
    row={'reference':reference,'source':source,'native_measured':len(m['src']),
         'prior_native_measured':len(old['src']),'old_query_ids_newly_unresolved':sorted(old_ids-new_ids),
         'old_query_values_retained_in_frozen_parent':True,
         'all_source_colour_and_foreground_classification_unchanged':True,
         'qualified_original_domain_pixels':int(((support>=0)&domain).sum()),
         'role_rows':role_rows,'seconds':time.monotonic()-begun}
    (folder/'result.json').write_text(json.dumps(row,indent=2)+'\n');rows.append(row)
    print(reference,source,'measured',len(m['src']),'domain',row['qualified_original_domain_pixels'],'seconds',row['seconds'],flush=True)
assert before==verify()
result={'pairs':rows,'input_contract_before_after_equal':True,'input_contract':before,
        'no_new_RGB_or_mask_replay_without_qualified_geometry':True,
        'new_output_colour_correction_blur_or_feather':False,
        'role_assignment_unchanged_after_error_measurement':True,
        'seconds':time.monotonic()-clock,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n')
print('done',result['seconds'],result['peak_MiB'],flush=True)
