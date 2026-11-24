"""Fix knot ownership using identical frozen measurements/reservations."""
from pathlib import Path
import json,hashlib,resource,sys,time
import numpy as np
Q=Path(__file__).resolve().parent;sys.path.insert(0,str(Q))
from background_layers import VisibleBackgroundLayers
from mesh_cache import pack,unpack
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
oldpath=Q/'layers-final/all-models-frozen-before-evaluation.json';old=json.loads(oldpath.read_text())
assert old['method_SHA256']==sha(Q/'failed-first/background_layers-v4.py')
plan=json.loads((Q/'real-observations/frozen-background-observations-before-fit.json').read_text())
dest=Q/'layers-exclusive';dest.mkdir(exist_ok=False);clock=time.monotonic();records=[]
(dest/'protocol-before-refit.json').write_text(json.dumps({'same_47_pairs_measurements_reservation_indices':True,
 'original_model_SHA256':sha(oldpath),'method_SHA256':sha(Q/'background_layers.py'),'cache_SHA256':sha(Q/'mesh_cache.py'),
 'compiled_map_SHA256':sha(Q/'compiled_background_map.py'),'only_fix':'each background anchor has one layer; no new data or threshold changes'},indent=2)+'\n')
for row in old['records']:
 begun=time.monotonic();pid=row['id'];folder=dest/pid;folder.mkdir();m=np.load(row['new_observations_path'])
 reservation=Q/'layers-final'/pid/'frozen-reservation.npz';assert sha(reservation)==row['reservation_SHA256']
 ids=np.load(reservation)['training_indices'];shape=plan['scenes'][row['scene']]['shape'];discovery=np.ones(len(ids),bool)
 forward=VisibleBackgroundLayers(m['reverse_ref'][ids],m['reverse_src'][ids],shape,discovery=discovery)
 backward=VisibleBackgroundLayers(m['src'][ids],m['ref'][ids],shape,discovery=discovery)
 files=[]
 for name,model,points in [('forward',forward,m['reverse_ref']),('backward',backward,m['src'])]:
  members=[int(i) for mm in model.models for i in mm['mesh_anchor_indices']];assert len(members)==len(set(members))
  p=folder/(name+'.npz');np.savez_compressed(p,**pack(model))
  with np.load(p) as a:restored=unpack(a)
  before=model.predict(points);after=restored.predict(points)
  for k in before:assert np.array_equal(before[k],after[k],equal_nan=True)
  files.append({'direction':name,'path':str(p.relative_to(Q)),'SHA256':sha(p),'summary':model.summary(),
   'all_visible_knots_exclusive':True,'actual_all_queries_cache_roundtrip_equal':True})
 # Keep exact original reserved indices as a new bound read-only copy.
 with np.load(reservation) as a:np.savez_compressed(folder/'frozen-reservation.npz',**{k:a[k] for k in a.files})
 record={**{k:v for k,v in row.items() if k not in ['files','seconds']},'files':files,
  'reservation_SHA256':sha(folder/'frozen-reservation.npz'),'seconds':time.monotonic()-begun}
 (folder/'frozen-before-evaluation.json').write_text(json.dumps(record,indent=2)+'\n');records.append(record)
 print(pid,'exclusive layers',len(forward.models),len(backward.models),'seconds',round(record['seconds'],3),flush=True)
result={'records':records,'method_SHA256':sha(Q/'background_layers.py'),'cache_method_SHA256':sha(Q/'mesh_cache.py'),
 'compiled_map_SHA256':sha(Q/'compiled_background_map.py'),'identical_prior_training_and_held_regions':True,
 'all_models_frozen_before_new_evaluation_or_RGB':True,'seconds':time.monotonic()-clock,'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'all-models-frozen-before-evaluation.json').write_text(json.dumps(result,indent=2)+'\n');print('COMPLETE47 exclusive-layer models',round(result['seconds'],3),flush=True)
