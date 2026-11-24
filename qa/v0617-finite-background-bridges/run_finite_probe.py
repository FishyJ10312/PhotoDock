"""Exactly six new edges and two frozen native paths; no adaptive wider search."""
from pathlib import Path
import json,resource,sys,time
Q=Path(__file__).resolve().parent;W=Q.parents[1];PARENT=Q.parent/'v0616-visible-background-surfaces'
OBS=Q.parent/'v0615-native-background-context';PRIOR=Q.parent/'v0614-stable-geometry';OLD=Q.parent/'v0613-shared-surfaces'
sys.path[:0]=[str(Q),str(PARENT),str(PRIOR),str(OLD),str(OBS),str(W)]
import cv2
import numpy as np
from verify_inputs import verify,sha
from photometric_observations import measurements_at_frozen_pose
from role_surfaces import qualify_role_surfaces,guard_frozen_roles
from retained_guards import role_digest
from stable_support import support_at
from native_path_trace import trace_native_path
from path_certificate import certify

cv2.setNumThreads(1);before=verify();prepared=Q/'prepared'
bindings=json.loads((prepared/'bindings-before-real.json').read_text());assert bindings['input_contract']==before
assert sha(Q/'protocol-before-real.json')==bindings['protocol_sha256']
for name,expected in bindings['current_method_sha256'].items():assert sha(Q/name)==expected
for name,expected in bindings['frozen_parent_method_sha256'].items():assert sha(PARENT/name)==expected
for name,expected in bindings['prepared_arrays'].items():assert sha(prepared/name)==expected
protocol=json.loads((Q/'protocol-before-real.json').read_text());definition=json.loads((PARENT/'background-roles-before-real.json').read_text())
labels=np.load(PARENT/'roles-converged/labels.npy');components=np.load(prepared/'components.npy')
nodes={};old_data={};old_models={}
for row in bindings['nodes']:
    i=row['source'];path=OBS/'balanced-observations/full'/f'{i:02d}.npz';assert sha(path)==row['frozen_native_observation_sha256']
    with np.load(path) as a:nodes[i]={k:a[k] for k in a.files}
    if i:
        with np.load(OLD/'probe/b'/f'{i:02d}-measurements.npz') as a:old_data[i]={k:a[k] for k in a.files}
        old_models[i]=json.loads((OLD/'probe/b'/f'{i:02d}-fields.json').read_text())['fields'].get('models',[])
domain=np.load(PRIOR/'exact-selection/b/domain.npy');halo=cv2.dilate(domain.astype(np.uint8),np.ones((3,3),np.uint8))>0
yy,xx=np.where(halo);queries=np.column_stack((xx+150,yy+330)).astype(np.float32)
query_components=components[yy+330,xx+150]
missing=np.load(OBS/'initial-context/missing-geometry.npy')
required=np.load(OBS/'initial-context/required.npy')
dest=Q/'real';dest.mkdir(exist_ok=False)
start=time.monotonic();deadline=start+protocol['budget']['real_compute_wall_seconds']
edge_records={};edge_rows=[];path_rows=[];new_geometry=np.zeros(domain.shape,bool);exhausted=False


def within_budget():
    if time.monotonic()>deadline:raise TimeoutError('finite real computation budget exhausted; no wider retry')


try:
    for reference,source in protocol['unique_directed_edges']:
        within_budget();begun=time.monotonic();folder=dest/f'edge-{reference:02d}-{source:02d}';folder.mkdir()
        roles=np.load(prepared/f'node-{reference:02d}-query-roles.npy')
        cohort=json.loads((prepared/f'edge-{reference:02d}-{source:02d}-cohort.json').read_text())
        measured,audit=measurements_at_frozen_pose(nodes[reference],nodes[source])
        known=np.flatnonzero(np.isin(audit['query_status'],['reference_patch_unobservable','source_patch_unobservable']))
        assert known.tolist()==cohort['known_occluded_or_masked_queries']
        fields=qualify_role_surfaces(measured,roles,definition,labels.shape,query_status=audit['query_status'])
        guards=[]
        for node in sorted({reference,source}-{0}):
            guards.append(guard_frozen_roles(fields,old_data[node],old_models[node],[150,330],labels,expected_roles_digest=role_digest(old_models[node])))
        for j,model in enumerate(fields.get('models',[])):
            model['whole_role_before_original_guards']=bool(model['accepted'])
            model['old_complete_original_challenges']=[g[j] for g in guards]
            model['accepted']=bool(model['accepted'] and all(g[j]['accepted'] for g in guards))
            model['selection']='original' if model['accepted'] else 'none'
        fields['accepted']=any(m['accepted'] for m in fields.get('models',[]))
        summaries={}
        for role in protocol['target_original_role_ids']:
            model=next((m for m in fields['models'] if m['observation_role_id']==role),None)
            indices=np.flatnonzero(roles[measured['reference_indices']]==role)
            observed=np.maximum(np.linalg.norm(measured['src'][indices]-measured['ref'][indices],axis=1),np.linalg.norm(measured['reverse_src'][indices]-measured['reverse_ref'][indices],axis=1))
            comparison=model['comparison']['original'] if model else {}
            known_bound=comparison.get('maximum_discovery_px') is not None and comparison.get('maximum_holdout_px') is not None
            complete=bool(model) and not model['unmeasured_independently_observable_query_ids']
            error=max(comparison['maximum_discovery_px'],comparison['maximum_holdout_px']) if known_bound and complete else None
            summaries[role]={'whole_role_accepted':bool(model and model['accepted']),
                             'maximum_complete_geometry_error_px':error,
                             'maximum_observed_cycle_px':comparison.get('maximum_observed_cycle_px') if complete else None,
                             'predeclared_visible_queries':len(cohort['visible_query_ids_by_original_role'][str(role)]),
                             'measured_queries':len(indices),
                             'observed_only_diagnostic_max_error_px':float(observed.max()) if len(observed) else None,
                             'unresolved_query_ids':model['unmeasured_independently_observable_query_ids'] if model else cohort['visible_query_ids_by_original_role'][str(role)],
                             'qualification_reason':model['reason'] if model else 'no_complete_surface_hypothesis',
                             'old_bad_challenge_counts':[len(g['bad_old_indices']) for g in model['old_complete_original_challenges']] if model else [],
                             'unknown_values_never_replaced_by_zero':True}
        np.savez(folder/'measurements.npz',**measured)
        (folder/'queries.json').write_text(json.dumps(audit,indent=2)+'\n');(folder/'fields.json').write_text(json.dumps(fields,indent=2)+'\n')
        row={'reference':reference,'source':source,'roles':summaries,'seconds':time.monotonic()-begun}
        (folder/'result.json').write_text(json.dumps(row,indent=2)+'\n')
        edge_records[(reference,source)]={'fields':fields,'summary':summaries};edge_rows.append(row)
        print('edge',reference,source,{k:(v['whole_role_accepted'],v['maximum_complete_geometry_error_px'],len(v['unresolved_query_ids'])) for k,v in summaries.items()},row['seconds'],flush=True)
    for index,path in enumerate(protocol['paths']):
        within_budget();begun=time.monotonic();folder=dest/f'path-{index:02d}';folder.mkdir()
        cohort=json.loads((prepared/f'path-{index:02d}-cohort.json').read_text());ids=np.asarray(cohort['fixed_reference_query_ids'],np.int32)
        points=nodes[23]['points'][ids];roles=np.load(prepared/'node-23-query-roles.npy')[ids]
        xy=np.rint(points).astype(int);component_ids=components[xy[:,1],xy[:,0]]
        traces,arrays=trace_native_path(path,points,ids,roles,component_ids,nodes,labels,components,deadline=deadline)
        np.savez(folder/'native-traces.npz',**arrays)
        certificates=[];path_scope=np.zeros(domain.shape,bool)
        for trace in traces:
            role,component=trace['role_id'],trace['component_id']
            edges=[edge_records[(a,b)]['summary'][role] for a,b in zip(path[:-1],path[1:])]
            certificate=certify(edges,trace,material_identity_verified=role==1)
            certificate.update(role_id=role,component_id=component,
                               role3_identity_unresolved_before_errors_not_a_dynamic_reclassification=role==3)
            region=np.zeros(domain.shape,bool)
            if certificate['accepted_geometry']:
                subset=np.flatnonzero(query_components==component)
                if len(subset):
                    valid=np.ones(len(subset),bool)
                    for a,b in zip(path[:-1],path[1:]):
                        fields=edge_records[(a,b)]['fields'];assignment=support_at(fields,queries[subset])
                        good_models=[j for j,m in enumerate(fields['models']) if m['accepted'] and m['observation_role_id']==role]
                        valid&=np.isin(assignment,good_models)
                    anchor_points=nodes[23]['points'][np.asarray(trace['fixed_query_ids'],int)]
                    hull=cv2.convexHull(anchor_points)
                    valid&=np.array([cv2.pointPolygonTest(hull,(float(p[0]),float(p[1])),False)>=0 for p in queries[subset]])
                    chosen=subset[valid];region[yy[chosen],xx[chosen]]=True
            certificate['original_target_geometry_pixels']=int((region&domain).sum())
            certificate['new_required_missing_geometry_pixels']=int((region&missing).sum())
            path_scope|=region;certificates.append({'trace':trace,'edges':edges,'certificate':certificate})
        np.save(folder/'geometry-scope.npy',path_scope);new_geometry|=path_scope
        row={'index':index,'path':path,'fixed_visibility_cohort_queries':len(ids),'components':certificates,
             'new_required_missing_geometry_pixels':int((path_scope&missing).sum()),
             'actual_native_forward_reverse_and_direct_closing_observations':True,
             'no_colour_or_foreground_reclassification':True,'seconds':time.monotonic()-begun}
        (folder/'result.json').write_text(json.dumps(row,indent=2)+'\n');path_rows.append(row)
        print('path',path,'queries',len(ids),'new target',row['new_required_missing_geometry_pixels'],'seconds',row['seconds'],flush=True)
except TimeoutError as error:
    exhausted=True;(dest/'budget-stop.json').write_text(json.dumps({'reason':str(error),'no_retry_or_RGB':True},indent=2)+'\n')

np.save(dest/'candidate-geometry-scope.npy',new_geometry)
assert before==verify()
result={'input_contract_before_after_equal':True,'input_contract':before,'predeclared_protocol_sha256':bindings['protocol_sha256'],
        'budget_exhausted':exhausted,'all_six_declared_edges_measured':len(edge_rows)==6,'all_two_declared_paths_measured':len(path_rows)==2,
        'edges':edge_rows,'paths':path_rows,'new_required_missing_geometry_pixels':int((new_geometry&missing).sum()),
        'qualified_colour_sampling_support_pixels':0,'independent_no_person_no_shadow_colour_evidence_not_supplied':True,
        'RGB_mask_replay_performed':False,'new_complete_removal_adopted':False,
        'original_main_roles_complete_challenges_and_53_scopes_retained':True,
        'basic_beta_not_approved_scope_reduction_or_publication':True,
        'seconds_real_compute':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n')
print('done',result['seconds_real_compute'],result['peak_MiB'],'new geometry',result['new_required_missing_geometry_pixels'],'budget stop',exhausted,flush=True)
