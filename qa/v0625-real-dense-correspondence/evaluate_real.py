"""First native real observation challenge, no physical GT or removal claim."""
from pathlib import Path
import hashlib,json,resource,time
import numpy as np
from dense_evidence import sample,footprint_clear,context_supported,project,observe
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
plan=json.loads((Q/'fixed-plan-before-inference.json').read_text())
challenges=json.loads((Q/'observation-challenges-before-evaluation.json').read_text())
frozen=json.loads((Q/'dense-first/all-predictions-frozen-before-evaluation.json').read_text())
assert frozen['plan_SHA256']==sha(Q/'fixed-plan-before-inference.json')
assert frozen['method_SHA256']==sha(Q/'run_native_dense.py')
correction=json.loads((Q/'measurement-harness-correction.json').read_text())
assert challenges['helper_SHA256']==sha(Q/'failed-first/dense_evidence.py')
assert correction['fixed_helper_SHA256']==sha(Q/'dense_evidence.py')
assert correction['fixed_evaluator_SHA256']==sha(__file__)
out=Q/'real-corrected-evaluation';out.mkdir(exist_ok=False);clock=time.monotonic();results=[];scene_counts={}
content_roles=np.load(challenges['content_roles_path']);assert sha(challenges['content_roles_path'])==challenges['content_roles_SHA256']
def stats(x):
 a=np.asarray(x);finite=np.isfinite(a);v=a[finite]
 return {'count':int(a.size),'unknown':int((~finite).sum()),'mean':float(v.mean()) if len(v) else None,
  'median':float(np.median(v)) if len(v) else None,'p95':float(np.quantile(v,.95)) if len(v) else None,
  'p99':float(np.quantile(v,.99)) if len(v) else None,'max':float(v.max()) if len(v) else None,
  'all_points_le_0_5':bool(a.size and finite.all() and (v<=.5).all()),'fraction_le_0_5':float((finite&(a<=.5)).mean()) if a.size else None}
for pair,f in zip(plan['pairs'],frozen['pairs']):
 assert pair['id']==f['id'];arrays={}
 for row in f['records']:
  p=Q/row['path'];assert sha(p)==row['SHA256']
  with np.load(p) as a:arrays[row['direction']]={'flow':a['flow'],'support':a['tile_support']}
 fw,bw=arrays['forward'],arrays['backward'];meta=plan['scenes'][pair['scene']];rows=meta['frames']
 Href=np.asarray(rows[str(pair['reference'])]['base_source_to_main']);Hs=np.asarray(rows[str(pair['source'])]['base_source_to_main'])
 assert sha(pair['observation_path'])==pair['observation_SHA256']
 obs=np.load(pair['observation_path']);points=obs['start'];expected=obs['end']
 mapped,cycle,supported=observe(fw['flow'],bw['flow'],fw['support'],bw['support'],points)
 returned,reverse_cycle,reverse_supported=observe(bw['flow'],fw['flow'],bw['support'],fw['support'],expected)
 forward_error=np.linalg.norm(mapped-expected,axis=-1);reverse_error=np.linalg.norm(returned-points,axis=-1)
 error=np.maximum(forward_error,reverse_error)
 baseline=project(np.linalg.inv(Hs)@Href,points)
 baseline_back=project(np.linalg.inv(Href)@Hs,expected)
 olderror=np.maximum(np.linalg.norm(baseline-expected,axis=-1),np.linalg.norm(baseline_back-points,axis=-1))
 actual_cycle=np.maximum(cycle,reverse_cycle);context=supported&reverse_supported
 trusted=context&(actual_cycle<=.3);bad=trusted&(error>.5)
 challenge=next(r for r in challenges['pairs'] if r['id']==pair['id'])
 missing=len(challenge['old_unmatched_reference_ids'])+len(challenge.get('unresolved_query_ids',[]))
 # Classical observations can falsify agreement, never certify true geometry.
 row={'id':pair['id'],'native_shape':f['native_shape'],'all_original_observations':len(points),'retained_prior_unresolved_or_unmatched_ids':missing,
  'original_camera_vs_independent_observations':stats(olderror),'dense_vs_independent_observations':stats(error),
  'cycle_le_0_3_and_supported':int(trusted.sum()),'low_cycle_but_observation_error_gt_0_5':int(bad.sum()),
  'same_fixed_observation_set_old_and_new':True,'no_error_tail_or_unknown_points_removed':True,
  'all_observation_gate':bool((error<=.5).all() and trusted.all() and missing==0),
  'not_absolute_geometry_or_physical_accuracy_GT':True,'no_background_or_RGB_authorization':True,'roles':{}}
 if pair['scene']=='b':
  aligned=project(Href,points);x=np.clip(np.rint(aligned[:,0]).astype(int),0,content_roles.shape[1]-1);y=np.clip(np.rint(aligned[:,1]).astype(int),0,content_roles.shape[0]-1)
  labels=content_roles[y,x]
  for rid in range(7):
   take=labels==rid;declared=challenge.get('roles',{}).get(str(rid),{})
   row['roles'][str(rid)]={'observed':int(take.sum()),'original':stats(olderror[take]),'dense':stats(error[take]),
    'predeclared_unresolved_ids':declared.get('not_in_frozen_measured_observations',[]),
    'nonrigid_water_never_static_background_or_removal_foreground':rid==4}
 np.savez_compressed(out/(pair['id']+'-observations.npz'),points=points,expected=expected,mapped=mapped,reverse_mapped=returned,
  error=error,baseline_error=olderror,cycle=actual_cycle,supported=context,trusted=trusted,bad=bad,
  reference_indices=obs['reference_indices'],group=obs['group'])
 # Whole pre-existing output ROI/domain, not a successful sub-window.
 domain=np.load(W/'qa/v0614-stable-geometry/exact-selection'/pair['scene']/'domain.npy')
 required_path=(W/'qa/v0614-stable-geometry/verified-transport/b/required.npy' if pair['scene']=='b'
  else W/'qa/v0608-region-cohorts/plans-local/a/protected.npy')
 required=np.load(required_path,mmap_mode='r')[pair['reference']]
 assert required.shape==domain.shape
 xx0,yy0,xend,yend=meta['box'];h,w=domain.shape
 with np.load(rows[str(pair['reference'])]['exclusion']) as a:refblock=a['foreground']|a['manual_keep']
 with np.load(rows[str(pair['source'])]['exclusion']) as a:srcblock=a['foreground']|a['manual_keep']
 shadow_path=W/'qa/v0613-shared-surfaces/probe'/pair['scene']/'unknown-shadow-proposals.npy'
 shadow=np.load(shadow_path,mmap_mode='r')[pair['source']]
 bodyhit=np.zeros((h,w),bool);refhit=bodyhit.copy();weak=bodyhit.copy();shadowhit=bodyhit.copy();stable=bodyhit.copy();unknown_shadow_domain=bodyhit.copy()
 for top in range(0,h,32):
  bottom=min(h,top+32);yy,xx=np.mgrid[top:bottom,:w];aligned=np.column_stack([xx.ravel()+xx0,yy.ravel()+yy0])
  start=project(np.linalg.inv(Href),aligned);end,cy,ok=observe(fw['flow'],bw['flow'],fw['support'],bw['support'],start)
  rc=footprint_clear(refblock,start);sc=footprint_clear(srcblock,end)
  source_aligned=project(Hs,end)-np.array([xx0,yy0]);clean_shadow=footprint_clear(shadow,source_aligned)
  sh,sv=sample(shadow.astype(np.float32),source_aligned)
  shape=(bottom-top,w);bodyhit[top:bottom]=(~sc).reshape(shape);refhit[top:bottom]=(~rc).reshape(shape)
  shadowhit[top:bottom]=(sv&(sh>0)).reshape(shape);unknown_shadow_domain[top:bottom]=(~sv).reshape(shape)
  c=ok&(cy<=.3);stable[top:bottom]=c.reshape(shape)
  weak[top:bottom]=(c&rc&sc&clean_shadow).reshape(shape)
 scene_counts.setdefault(pair['scene'],np.zeros((h,w),np.uint8));scene_counts[pair['scene']]+=weak.astype(np.uint8)
 row['whole_original_domain']={'pixels':int(domain.sum()),'required_reference_pixels':int((required&domain).sum()),
  'required_input_path':str(required_path),'required_input_SHA256':sha(required_path),
  'candidate_body_or_manual_keep_footprint_hits':int((bodyhit&domain).sum()),
  'reference_foreground_or_keep_footprint':int((refhit&domain).sum()),
  'source_shadow_proposal_hits':int((shadowhit&domain).sum()),'source_shadow_proposal_outside_known_ROI':int((unknown_shadow_domain&domain).sum()),
  'supported_actual_cycle_le_0_3':int((stable&domain).sum()),
  'conditional_proposal_clear_both_ends':int((weak&domain).sum()),
  'required_and_conditional_proposal_clear':int((weak&required&domain).sum()),
  'proposal_clear_masks_are_not_unshadowed_or_geometry_truth':True}
 np.savez_compressed(out/(pair['id']+'-domain.npz'),domain=domain,required=required,body_footprint_hit=bodyhit,
  reference_footprint_hit=refhit,shadow_proposal_hit=shadowhit,shadow_domain_unknown=unknown_shadow_domain,
  low_cycle=stable,conditional_proposal_clear=weak)
 p=out/(pair['id']+'.json');p.write_text(json.dumps(row,indent=2)+'\n');results.append(row)
 print(pair['id'],'old/new mean',row['original_camera_vs_independent_observations']['mean'],row['dense_vs_independent_observations']['mean'],
  'max',row['dense_vs_independent_observations']['max'],'false-cycle',int(bad.sum()),'bodyhits',row['whole_original_domain']['candidate_body_or_manual_keep_footprint_hits'],flush=True)
 del arrays,fw,bw,refblock,srcblock,bodyhit,refhit,weak,shadowhit,stable,unknown_shadow_domain
counts={}
for scene,value in scene_counts.items():
 domain=np.load(W/'qa/v0614-stable-geometry/exact-selection'/scene/'domain.npy')
 np.save(out/(scene+'-conditional-source-count.npy'),value)
 counts[scene]={'all_original_domain':int(domain.sum()),'three_conditional_mask_clear_sources':int(((value>=3)&domain).sum()),
  'actual_independently_correct_unshadowed_sources_authorized':0,'conditional_candidates_not_clean_source_truth':True}
result={'pairs':results,'three_source_proposals':counts,'actual_new_complete_removal_scopes_passed':0,
 'safe_background_admission':False,'new_final_RGB':False,'full_removal_or_release_pass':False,
 'same_original53scopes_and26windows_retained_not_all_reprocessed':True,
 'pretrained_inference_not_model_training':True,'seconds':time.monotonic()-clock,
 'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(out/'result.json').write_text(json.dumps(result,indent=2)+'\n')
print('DONE first real evaluation; full removal remains unqualified',flush=True)
