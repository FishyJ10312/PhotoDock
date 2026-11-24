"""Final fixed background-layer trial, with ROI-first anchors and old holdout."""
from pathlib import Path
import hashlib,json,resource,sys,time
import cv2,numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path[:0]=[str(Q),str(W/'qa/v0613-shared-surfaces')]
from shared_surfaces import measurements
from background_layers import VisibleBackgroundLayers
from mesh_cache import pack,unpack
cv2.setNumThreads(1);sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest();clock=time.monotonic()
source=Q/'balanced-background/frozen-before-final-fit.json';balanced=json.loads(source.read_text());plan=json.loads((Q/'real-observations/frozen-background-observations-before-fit.json').read_text())
assert balanced['method_SHA256']==sha(Q/'background_layers.py')
rows={(r['scene'],r['frame']):r for r in balanced['records']};pairs=[(s,0,i) for s in 'ab' for i in range(1,24)]+[('b',23,0)]
dest=Q/'layers-final';dest.mkdir(exist_ok=False);records=[]
(dest/'protocol-before-fit.json').write_text(json.dumps({'pairs':pairs,'observations_SHA256':sha(source),
 'method_SHA256':sha(Q/'background_layers.py'),'cache_method_SHA256':sha(Q/'mesh_cache.py'),
 'compiled_map_SHA256':sha(Q/'compiled_background_map.py'),
 'old_odd64px_reference_cells_and3px_boundary_margin_never_fitted':True,
 'new_mesh_only_in_observed_hull_no_extrapolation_old_independent_error_gates_unchanged':True,
 'no_foreground_motion_or_old_validation_endpoints_or_RGB_residual_in_fit':True},indent=2)+'\n')
def load(scene,i):
 row=rows[scene,i];p=Path(row['observation']);assert sha(p)==row['observation_SHA256']
 with np.load(p) as a:return {k:a[k] for k in a.files}
for scene,ref,src in pairs:
 begun=time.monotonic();pid=f'{scene}-{ref:02d}-{src:02d}';folder=dest/pid;folder.mkdir()
 a=load(scene,ref);b=load(scene,src);m,info=measurements(a,b);shape=a['gray'].shape
 measured=folder/'visible-background-observations.npz';np.savez_compressed(measured,**m)
 offset=np.asarray(plan['scenes'][scene]['box'][:2]) if ref==0 else np.zeros(2)
 z=m['reverse_ref']-offset;mod=np.mod(z,64);even=((np.floor(z[:,0]/64)+np.floor(z[:,1]/64)).astype(int)%2)==0
 take=even&(mod.min(1)>=3)&(mod.max(1)<=61);ids=np.flatnonzero(take)
 np.savez_compressed(folder/'frozen-reservation.npz',training_indices=ids,held_or_boundary_indices=np.flatnonzero(~take),origin=offset)
 forward=VisibleBackgroundLayers(m['reverse_ref'][ids],m['reverse_src'][ids],shape,discovery=np.ones(len(ids),bool))
 backward=VisibleBackgroundLayers(m['src'][ids],m['ref'][ids],shape,discovery=np.ones(len(ids),bool))
 files=[]
 for name,model,query in [('forward',forward,m['reverse_ref']),('backward',backward,m['src'])]:
  target=folder/(name+'.npz');np.savez_compressed(target,**pack(model))
  with np.load(target) as data:restored=unpack(data)
  aa=model.predict(query);bb=restored.predict(query)
  for key in aa:assert np.array_equal(aa[key],bb[key],equal_nan=True)
  files.append({'direction':name,'path':str(target.relative_to(Q)),'SHA256':sha(target),
   'summary':model.summary(),'actual_all_queries_cache_roundtrip_equal':True})
 record={'id':pid,'scene':scene,'reference':ref,'source':src,'files':files,'measured':info,
  'training_count':len(ids),'new_observations_count':len(m['src']),'new_observations_path':str(measured),
  'new_observations_SHA256':sha(measured),'reservation_SHA256':sha(folder/'frozen-reservation.npz'),
  'frozen_before_original_old_challenge_scoring_and_RGB':True,'seconds':time.monotonic()-begun}
 (folder/'frozen-before-evaluation.json').write_text(json.dumps(record,indent=2)+'\n');records.append(record)
 print(pid,'visible',len(m['src']),'train',len(ids),'layers',len(forward.models),len(backward.models),'seconds',round(record['seconds'],3),flush=True)
 del a,b,m,forward,backward
result={'records':records,'balanced_observations_SHA256':sha(source),'method_SHA256':sha(Q/'background_layers.py'),
 'cache_method_SHA256':sha(Q/'mesh_cache.py'),'compiled_map_SHA256':sha(Q/'compiled_background_map.py'),
 'all47_models_frozen_before_original_challenges_and_RGB':True,'seconds':time.monotonic()-clock,
 'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'all-models-frozen-before-evaluation.json').write_text(json.dumps(result,indent=2)+'\n');print('COMPLETE final47 models',round(result['seconds'],3),flush=True)
