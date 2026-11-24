"""Fit background-only layers once; all original external challenges withheld."""
from pathlib import Path
import hashlib,json,resource,sys,time
import cv2,numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path[:0]=[str(Q),str(W/'qa/v0613-shared-surfaces')]
from shared_surfaces import measurements
from background_layers import VisibleBackgroundLayers
from mesh_cache import pack,unpack
cv2.setNumThreads(1);sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
source=Q/'real-observations/frozen-background-observations-before-fit.json';plan=json.loads(source.read_text())
assert plan['method_SHA256']==sha(Q/'background_layers.py')
dest=Q/'layers-first';dest.mkdir(exist_ok=False);clock=time.monotonic();records=[]
pairs=[(s,0,i) for s in 'ab' for i in range(1,24)]+[('b',23,0)]
(dest/'protocol-before-fit.json').write_text(json.dumps({'pairs':pairs,'background_observations_SHA256':sha(source),
 'method_SHA256':sha(Q/'background_layers.py'),'cache_method_SHA256':sha(Q/'mesh_cache.py'),
 'independent_old_all_challenges_withheld_from_fit':True,'no_foreground_dense_flow_or_output_RGB_input':True,
 'same_original53scopes26windows_and_output_main0':True},indent=2)+'\n')
def load(row):
 p=Path(row['observation']);assert sha(p)==row['observation_SHA256']
 with np.load(p) as a:return {k:a[k] for k in a.files}
for scene,ref,src in pairs:
 begun=time.monotonic();pid=f'{scene}-{ref:02d}-{src:02d}';folder=dest/pid;folder.mkdir()
 rows=plan['scenes'][scene]['rows'];a=load(rows[ref]);b=load(rows[src])
 m,info=measurements(a,b);shape=a['gray'].shape
 np.savez_compressed(folder/'visible-background-observations.npz',**m)
 fixed=m['reverse_ref'];discovery=((np.floor(fixed[:,0]/64)+np.floor(fixed[:,1]/64)).astype(int)%2)==0
 # Distinct forward and reverse original-image measurements, not an inverted fit.
 forward=VisibleBackgroundLayers(m['reverse_ref'],m['reverse_src'],shape,discovery=discovery)
 backward=VisibleBackgroundLayers(m['src'],m['ref'],shape,discovery=discovery)
 files=[]
 for name,model in [('forward',forward),('backward',backward)]:
  arrays=pack(model);p=folder/(name+'.npz');np.savez_compressed(p,**arrays)
  with np.load(p) as encoded:restored=unpack(encoded)
  # Actual-cache integration check uses all observed reference points, not a
  # replacement fixture. No re-fit or point reassignment may happen at reload.
  query=m['reverse_ref'] if name=='forward' else m['src'];before=model.predict(query);after=restored.predict(query)
  for key in before:assert np.array_equal(before[key],after[key],equal_nan=True),key
  files.append({'direction':name,'path':str(p.relative_to(Q)),'SHA256':sha(p),'summary':model.summary(),
      'actual_all_anchor_cache_roundtrip_bit_equal':True})
 record={'id':pid,'scene':scene,'reference':ref,'source':src,'new_visible_background_match':info,
  'visible_background_observations':len(m['src']),'frozen_before_independent_old_challenges_or_RGB_sampling':True,
  'files':files,'seconds':time.monotonic()-begun}
 (folder/'frozen-before-evaluation.json').write_text(json.dumps(record,indent=2)+'\n');records.append(record)
 print(pid,'backgrounds',len(m['src']),'layers',len(forward.models),len(backward.models),'seconds',round(record['seconds'],3),flush=True)
 del a,b,m,forward,backward
result={'records':records,'all47background_models_frozen_before_old_challenges':True,
 'background_observations_SHA256':sha(source),'method_SHA256':sha(Q/'background_layers.py'),'cache_method_SHA256':sha(Q/'mesh_cache.py'),
 'seconds':time.monotonic()-clock,'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,
 'no_new_training_or_foreground_flow':True}
(dest/'all-models-frozen-before-evaluation.json').write_text(json.dumps(result,indent=2)+'\n')
print('COMPLETE47 background models',round(result['seconds'],3),flush=True)
