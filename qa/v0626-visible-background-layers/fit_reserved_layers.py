"""Explicit old spatial holdout reservation; same frozen native observations."""
from pathlib import Path
import argparse,hashlib,json,resource,sys,time
import cv2,numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(Q))
from background_layers import VisibleBackgroundLayers
from mesh_cache import pack,unpack
cv2.setNumThreads(1);sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
initial=Q/'layers-first/all-models-frozen-before-evaluation.json';old=json.loads(initial.read_text())
plan=json.loads((Q/'real-observations/frozen-background-observations-before-fit.json').read_text())
fix=json.loads((Q/'secondary-layer-correction.json').read_text())
assert old['method_SHA256']==fix['previous_method_SHA256'] and fix['fixed_method_SHA256']==sha(Q/'background_layers.py')
parser=argparse.ArgumentParser();parser.add_argument('--output',default='layers-reserved-v3');args=parser.parse_args()
dest=Q/args.output;assert dest.parent==Q;dest.mkdir(exist_ok=False);clock=time.monotonic();records=[]
reservation={'first_fit_path':str(initial),'first_fit_SHA256':sha(initial),
 'first_models_retained_not_used_as_independent_evidence':'Same images and possible exact overlap with old observations; no metrics were used to select reservation.',
 'fixed_reservation':'original64px reference checkerboard odd cells plus3px boundary margin; old cropped reference origin for main0, global origin for reference23',
 '3px_margin_reason':'native old/new subpixel measurement perturbations must not cross2px accepted observation-initialisation bounds into a held cell',
 'no_observed_error_value_or_RGB_residual_selects_training':True,
 'new_layer_method_SHA256':sha(Q/'background_layers.py'),'cache_method_SHA256':sha(Q/'mesh_cache.py'),
 'all_original_discovery_holdout_points_scopes_and_keeps_still_scored':True,'models':[]}
for row in old['records']:
 scene=row['scene'];ref=row['reference'];src=row['source'];pid=row['id'];folder=dest/pid;folder.mkdir()
 path=Q/'layers-first'/pid/'visible-background-observations.npz'
 m=np.load(path);p=m['reverse_ref'];origin=np.array(plan['scenes'][scene]['box'][:2]) if ref==0 else np.zeros(2)
 z=p-origin;mod=np.mod(z,64);even=((np.floor(z[:,0]/64)+np.floor(z[:,1]/64)).astype(int)%2)==0
 inside=(mod.min(1)>=3)&(mod.max(1)<=61);train=even&inside
 np.savez_compressed(folder/'frozen-reservation.npz',training_indices=np.flatnonzero(train),held_or_boundary_indices=np.flatnonzero(~train),origin=origin)
 reservation['models'].append({'id':pid,'observations_path':str(path),'observations_SHA256':sha(path),'training':int(train.sum()),
  'held_or_boundary':int((~train).sum()),'reference_checkerboard_origin':origin.tolist()})
(dest/'reservation-before-refit.json').write_text(json.dumps(reservation,indent=2)+'\n')
for oldrow,rr in zip(old['records'],reservation['models']):
 begun=time.monotonic();pid=oldrow['id'];folder=dest/pid;m=np.load(rr['observations_path']);ids=np.load(folder/'frozen-reservation.npz')['training_indices']
 shape=plan['scenes'][oldrow['scene']]['shape'];discovery=np.ones(len(ids),bool)
 forward=VisibleBackgroundLayers(m['reverse_ref'][ids],m['reverse_src'][ids],shape,discovery=discovery)
 backward=VisibleBackgroundLayers(m['src'][ids],m['ref'][ids],shape,discovery=discovery)
 files=[]
 for name,model,query in [('forward',forward,m['reverse_ref']),('backward',backward,m['src'])]:
  p=folder/(name+'.npz');np.savez_compressed(p,**pack(model))
  with np.load(p) as cache:loaded=unpack(cache)
  a=model.predict(query);b=loaded.predict(query)
  for key in a:assert np.array_equal(a[key],b[key],equal_nan=True)
  files.append({'direction':name,'path':str(p.relative_to(Q)),'SHA256':sha(p),'summary':model.summary(),'actual_all_queries_cache_roundtrip_equal':True})
 row={**{k:v for k,v in oldrow.items() if k not in ['files','seconds']},'files':files,'training_count':len(ids),
  'spatial_holdout_and_old_challenges_not_fitted':True,'seconds':time.monotonic()-begun}
 (folder/'frozen-before-evaluation.json').write_text(json.dumps(row,indent=2)+'\n');records.append(row)
 print(pid,'train',len(ids),'layers',len(forward.models),len(backward.models),'seconds',round(row['seconds'],3),flush=True)
result={'records':records,'reservation_SHA256':sha(dest/'reservation-before-refit.json'),
 'original_background_observations_SHA256':sha(Q/'real-observations/frozen-background-observations-before-fit.json'),
 'method_SHA256':sha(Q/'background_layers.py'),'cache_method_SHA256':sha(Q/'mesh_cache.py'),
 'all_models_frozen_before_old_evaluation_or_RGB_composition':True,
 'seconds':time.monotonic()-clock,'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'all-models-frozen-before-evaluation.json').write_text(json.dumps(result,indent=2)+'\n')
print('COMPLETE47 reserved-model pairs',round(result['seconds'],3),flush=True)
