"""Bind prior declared role IDs exactly; do not reclassify shifted endpoints."""
from pathlib import Path
import copy,hashlib,json
import numpy as np
Q=Path(__file__).resolve().parent
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
original=Q/'real-corrected-evaluation/result.json';result=json.loads(original.read_text())
challenge_path=Q/'observation-challenges-before-evaluation.json';challenges=json.loads(challenge_path.read_text())
def stats(a):
 a=np.asarray(a);ok=np.isfinite(a);v=a[ok]
 return {'count':int(a.size),'unknown':int((~ok).sum()),'mean':float(v.mean()) if len(v) else None,
  'median':float(np.median(v)) if len(v) else None,'p95':float(np.quantile(v,.95)) if len(v) else None,
  'p99':float(np.quantile(v,.99)) if len(v) else None,'max':float(v.max()) if len(v) else None,
  'all_points_le_0_5':bool(a.size and ok.all() and (v<=.5).all()),'fraction_le_0_5':float((ok&(a<=.5)).mean()) if a.size else None}
corrections=[]
for row in result['pairs']:
 challenge=next(c for c in challenges['pairs'] if c['id']==row['id'])
 if 'roles' not in challenge:continue
 p=Q/'real-corrected-evaluation'/(row['id']+'-observations.npz');a=np.load(p)
 ids=a['reference_indices'];labels=np.zeros(len(ids),np.uint8)
 for role,definition in challenge['roles'].items():
  labels[np.isin(ids,definition['all_predeclared_query_ids'])]=int(role)
 old_roles=copy.deepcopy(row['roles']);row['roles']={}
 for rid in range(7):
  take=labels==rid;declared=challenge['roles'].get(str(rid),{})
  row['roles'][str(rid)]={'observed':int(take.sum()),'original':stats(a['baseline_error'][take]),'dense':stats(a['error'][take]),
   'predeclared_unresolved_ids':declared.get('not_in_frozen_measured_observations',[]),
   'nonrigid_water_never_static_background_or_removal_foreground':rid==4,
   'membership':'exact original declared query IDs; others remain unknown; never shifted coordinate labels'}
 assert sum(v['observed'] for v in row['roles'].values())==row['all_original_observations']
 np.save(Q/'real-corrected-evaluation'/(row['id']+'-canonical-role-labels.npy'),labels)
 corrections.append({'id':row['id'],'original_role_counts':{k:v['observed'] for k,v in old_roles.items()},
  'canonical_role_counts':{k:v['observed'] for k,v in row['roles'].items()},
  'all_overall_metrics_native_arrays_predictions_and_domain_results_unchanged':True,'observation_SHA256':sha(p)})
result['canonical_role_membership']='original frozen visible query IDs, no reclassification by refined endpoint location'
dest=Q/'real-corrected-evaluation/canonical-result.json';assert not dest.exists();dest.write_text(json.dumps(result,indent=2)+'\n')
record=Q/'role-membership-correction.json';assert not record.exists();record.write_text(json.dumps({'first_full_evaluation_SHA256':sha(original),
 'frozen_challenges_SHA256':sha(challenge_path),'canonical_result_SHA256':sha(dest),
 'reason':'First role summary used rounded refined positions; original cohort query IDs must define roles. Point errors and all6overall comparisons do not change.',
 'rows':corrections,'not_new_inference_or_parameter_adjustment':True},indent=2)+'\n')
print(json.dumps(corrections,indent=2))
