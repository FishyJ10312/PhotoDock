"""Retain earlier unresolved queries and content roles before scoring new flow."""
from pathlib import Path
import hashlib,json,sys,datetime
import numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path[:0]=[str(W/'qa/v0614-stable-geometry'),str(W/'qa/v0613-shared-surfaces'),str(W)]
from verified_inputs import verify_scene
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
plan=json.loads((Q/'fixed-plan-before-inference.json').read_text());rows=[]
for pair in plan['pairs']:
 record={'id':pair['id'],'old_unmatched_reference_ids':pair['unmatched_reference_ids_retained_unknown']}
 if pair['scene']=='b' and pair['source'] in [0,22]:
  root=W/'qa/v0616-visible-background-surfaces';ref=pair['reference'];src=pair['source']
  cohort=root/'roles-converged'/f'ref-{ref:02d}-source-{src:02d}-cohort.json'
  query=root/'real-minimum-converged'/f'ref-{ref:02d}-source-{src:02d}'/'queries.json'
  c=json.loads(cohort.read_text());data=json.loads(query.read_text());a=np.load(pair['observation_path'])
  present=set(a['reference_indices'].tolist());statuses=data['query_status']
  record.update({'prior_cohort_path':str(cohort),'prior_cohort_SHA256':sha(cohort),
   'query_status_path':str(query),'query_status_SHA256':sha(query),
   'prior_all_query_count':len(statuses),'unresolved_query_ids':[i for i,s in enumerate(statuses) if s!='measured'],
   'roles':{role:{'all_predeclared_query_ids':ids,'not_in_frozen_measured_observations':[i for i in ids if i not in present]}
    for role,ids in c['independently_observable_query_ids_by_content_role'].items()}})
 rows.append(record)
roles=W/'qa/v0616-visible-background-surfaces/roles-converged/labels.npy'
windows=W/'qa/v0610-instance-ownership/whole-instance-candidate-fixed-windows.json'
out={'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'before_new_flow_evaluation':True,
 'prior_A_B_input_fingerprints':{s:verify_scene(s,compiled=True)['fingerprint'] for s in 'ab'},
 'pairs':rows,'content_roles_path':str(roles),'content_roles_SHA256':sha(roles),
 'windows_path':str(windows),'windows_SHA256':sha(windows),'windows_count':len(json.loads(windows.read_text())),
 'no_actual_geometry_truth_in_prior_classical_observations':True,
 'unresolved_points_not_silently_deleted_or_counted_as_correct':True,
 'helper_SHA256':sha(Q/'dense_evidence.py')}
p=Q/'observation-challenges-before-evaluation.json';assert not p.exists();p.write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps({'pairs':len(rows),'A_B_identity_verified':True,'windows':out['windows_count'],
 'all_old_unresolved_preserved':True},indent=2))
