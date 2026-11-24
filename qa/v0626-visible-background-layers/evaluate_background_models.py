"""Complete old challenge sets, with old spatial held regions never fitted."""
from pathlib import Path
import argparse,hashlib,json,resource,sys,time
import numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path[:0]=[str(Q),str(W/'qa/v0625-real-dense-correspondence')]
from mesh_cache import unpack
from compiled_background_map import CompiledBackgroundMap
from dense_evidence import project
from background_layers import _two_dimensional
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
parser=argparse.ArgumentParser();parser.add_argument('--root',default='layers-final');parser.add_argument('--output',default='geometry-final');args=parser.parse_args()
root=Q/args.root;assert root.parent==Q;frozen=json.loads((root/'all-models-frozen-before-evaluation.json').read_text())
plan=json.loads((Q/'real-observations/frozen-background-observations-before-fit.json').read_text())
assert frozen['method_SHA256']==sha(Q/'background_layers.py') and frozen['cache_method_SHA256']==sha(Q/'mesh_cache.py')
dest=Q/args.output;assert dest.parent==Q;dest.mkdir(exist_ok=False);clock=time.monotonic();records=[]
(dest/'protocol-before-scoring.json').write_text(json.dumps({'models_SHA256':sha(root/'all-models-frozen-before-evaluation.json'),
 'compiled_geometry_SHA256':sha(Q/'compiled_background_map.py'),'evaluation_SHA256':sha(__file__),
 'all_original_challenges_and_unmapped_points_retained':True,'old_held_region_reserved_before_fit':True,
 'original_native_half_pixel_point_three_cycle_gates_unchanged':True,
 'old_observations_are_same_scene_regression_not_calibrated_GT':True},indent=2)+'\n')
def stats(a):
 a=np.asarray(a);ok=np.isfinite(a);x=a[ok]
 return {'requested':len(a),'finite':int(ok.sum()),'unknown':int((~ok).sum()),'mean_finite':float(x.mean()) if len(x) else None,
  'max_finite':float(x.max()) if len(x) else None,'p95_finite':float(np.quantile(x,.95)) if len(x) else None,
  'fraction_all_requested_le0_5':float((ok&(a<=.5)).mean()) if len(a) else None}
def load(row,direction):
 item=next(v for v in row['files'] if v['direction']==direction);p=Q/item['path'];assert sha(p)==item['SHA256']
 with np.load(p) as a:return CompiledBackgroundMap(unpack(a))
for row in frozen['records']:
 pid=row['id'];scene=row['scene'];ref=row['reference'];src=row['source'];forward=load(row,'forward');backward=load(row,'backward')
 if ref==0:
  old_path=W/'qa/v0613-shared-surfaces/probe'/scene/f'{src:02d}-measurements.npz'
  with np.load(old_path) as m:old={k:m[k] for k in m.files}
  offset=np.asarray(plan['scenes'][scene]['box'][:2]);p=old['reverse_ref']+offset;q=old['reverse_src']+offset
  bp=old['src']+offset;bq=old['ref']+offset
  fields=json.loads((old_path.parent/f'{src:02d}-fields.json').read_text())['fields']
  held_indices=sorted(set(i for model in fields.get('models',[]) for i in model.get('holdout_indices',[])))
  held=np.zeros(len(p),bool);held[held_indices]=True
  ids=old['reference_indices']
 else:
  old_path=W/'qa/v0625-real-dense-correspondence/b-23-00-independent-observations.npz'
  with np.load(old_path) as m:old={k:m[k] for k in m.files}
  frames=plan['scenes'][scene]['rows']
  def H(i):
   a=frames[i]['base_source_to_main'];a=np.eye(3) if a is None else np.asarray(a)
   return np.vstack([a,[0,0,1]]) if a.shape==(2,3) else a
  p=project(H(ref),old['start']);q=project(H(src),old['end']);bp=q;bq=p;ids=old['reference_indices']
  held=((np.floor(p[:,0]/64)+np.floor(p[:,1]/64)).astype(int)%2)!=0
 a=forward.predict(p);b=backward.predict(bp);actual_back=backward.predict(a['mapping'])
 valid=np.isfinite(a['mapping']).all(1)&np.isfinite(b['mapping']).all(1)
 error=np.full(len(p),np.inf);error[valid]=np.maximum(np.linalg.norm(a['mapping'][valid]-q[valid],axis=1),np.linalg.norm(b['mapping'][valid]-bq[valid],axis=1))
 cycle=np.linalg.norm(actual_back['mapping']-p,axis=-1);cycle[~np.isfinite(cycle)]=np.inf
 baseline=np.maximum(np.linalg.norm(p-q,axis=-1),np.linalg.norm(bp-bq,axis=-1))
 supported=a['supported']&b['supported']&actual_back['supported'];common=np.isfinite(error)
 # Check actual spacing to old held points, not merely a named split.
 newm=np.load(row.get('new_observations_path',str(Q/'layers-first'/pid/'visible-background-observations.npz')))
 train_ids=np.load(root/pid/'frozen-reservation.npz')['training_indices'];train=newm['reverse_ref'][train_ids]
 nearest=np.full(int(held.sum()),np.inf);heldpoints=p[held]
 for start in range(0,len(heldpoints),128):
  z=heldpoints[start:start+128]
  if len(train):nearest[start:start+len(z)]=np.sqrt(((z[:,None,:]-train[None,:,:])**2).sum(-1).min(-1))
 exact_overlap=int((nearest<=.01).sum())
 layer_rows=[]
 if not forward.empty:
  maxlayer=int(forward.labels.max())
  for j in range(maxlayer+1):
   choose=a['layer']==j;dh=choose&held;dd=choose&~held
   accepted=bool(choose.sum()>=18 and dd.sum()>=12 and dh.sum()>=6 and _two_dimensional(p[dd]) and _two_dimensional(p[dh])
       and supported[choose].all() and (error[choose]<=.5).all() and (cycle[choose]<=.3).all() and exact_overlap==0)
   layer_rows.append({'layer':j,'all_old_assigned':int(choose.sum()),'old_discovery':int(dd.sum()),'old_holdout':int(dh.sum()),
    'all_assigned_error':stats(error[choose]),'held_error':stats(error[dh]),'max_actual_cycle':float(cycle[choose].max()) if choose.any() and np.isfinite(cycle[choose]).all() else None,
    'accepted_conditional_geometry':accepted})
 record={'id':pid,'scene':scene,'reference':ref,'source':src,'old_challenges_path':str(old_path),'old_challenges_SHA256':sha(old_path),
  'original_all':stats(baseline),'new_all':stats(error),'old_on_same_new_finite_points':stats(baseline[common]),'new_on_same_finite_points':stats(error[common]),
  'old_held_count':int(held.sum()),'new_held':stats(error[held]),'old_held_exact_training_overlaps':exact_overlap,
  'minimum_held_to_training_distance':float(nearest.min()) if len(nearest) else None,
  'native_supported_both_directions':int(supported.sum()),'actual_cycle_le0_3':int((supported&(cycle<=.3)).sum()),
  'all_complete_original_observation_gate':bool(len(p) and supported.all() and (error<=.5).all() and (cycle<=.3).all() and exact_overlap==0),
  'layers':layer_rows,'same_images_not_calibrated_geometry_truth':True,'source_unshadowed_RGB_not_authorized_by_this_check':True}
 np.savez_compressed(dest/(pid+'-all-challenges.npz'),reference=p,expected=q,back_reference=bp,back_expected=bq,
  predicted=a['mapping'],back_predicted=b['mapping'],baseline_error=baseline,error=error,cycle=cycle,
  supported=supported,held=held,layer=a['layer'],original_reference_indices=ids,nearest_training_distances_for_held=nearest)
 (dest/(pid+'.json')).write_text(json.dumps(record,indent=2)+'\n');records.append(record)
 print(pid,'all',len(p),'known',int(common.sum()),'held',int(held.sum()),'overlap',exact_overlap,'qualified layers',sum(v['accepted_conditional_geometry'] for v in layer_rows),flush=True)
result={'records':records,'all_original_points_retained':True,'old_held_exact_overlaps_total':sum(r['old_held_exact_training_overlaps'] for r in records),
 'all_scene_observation_gates_passed':sum(r['all_complete_original_observation_gate'] for r in records),
 'qualified_conditional_layers':sum(sum(v['accepted_conditional_geometry'] for v in r['layers']) for r in records),
 'calibrated_physical_background_or_no_shadow_proof':False,'complete_removal_pass':False,
 'seconds':time.monotonic()-clock,'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n');print('COMPLETE47 old full challenge evaluations',flush=True)
