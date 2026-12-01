"""Reuse existing ROI-first feature allocation; retain outside native context."""
from pathlib import Path
import json,hashlib,sys,time,resource
import cv2,numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path[:0]=[str(W/'qa/v0615-native-background-context'),str(W/'qa/v0613-shared-surfaces'),str(W)]
from balanced_features import observe_balanced
from imaging import read_rgb
from shared_surfaces import warp_source
from imaging import linear,encode
cv2.setNumThreads(1);sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest();clock=time.monotonic()
source=Q/'real-observations/frozen-background-observations-before-fit.json';plan=json.loads(source.read_text())
dest=Q/'balanced-background';dest.mkdir(exist_ok=False);records=[]
for scene in 'ab':
 folder=dest/scene;folder.mkdir();box=plan['scenes'][scene]['box'];x,y,r,b=box
 water=np.load(plan['scenes'][scene]['water_policy_path']);distance=cv2.distanceTransform((~water).astype(np.uint8),cv2.DIST_L2,5)
 for row in plan['scenes'][scene]['rows']:
  i=row['frame'];input_path=Path(row['observation']);assert sha(input_path)==row['observation_SHA256']
  if scene=='b':
   # Already has the validated cropped+outside streams. Do not repeat it.
   records.append({'scene':scene,'frame':i,'observation':str(input_path),'observation_SHA256':sha(input_path),'reuse_existing_balanced_stream':True});continue
  with np.load(input_path) as a:full={k:a[k] for k in a.files}
  raw=read_rgb(row['RGB'],4000);H=row['base_source_to_main'];pixels,_,_,_,_=warp_source(linear(raw),np.zeros(raw.shape[:2],bool),np.zeros(raw.shape[:2],bool),H,np.eye(3),raw.shape[:2])
  rgb=encode(pixels);assert np.array_equal(cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY),full['gray'])
  crop,obs=observe_balanced(rgb,full,box);before=len(obs['points']);p=obs['points'];ix=np.clip(np.rint(p[:,0]).astype(int),0,water.shape[1]-1);iy=np.clip(np.rint(p[:,1]).astype(int),0,water.shape[0]-1)
  keep=distance[iy,ix]>obs['footprints']+1
  for key in ['points','descriptors','footprints','stream']:obs[key]=obs[key][keep]
  target=folder/f'{i:02d}.npz';np.savez_compressed(target,**obs)
  records.append({'scene':scene,'frame':i,'observation':str(target),'observation_SHA256':sha(target),'full_gray_visible_and_RGB_unchanged':True,
   'old_global_anchors_inside_original_ROI':int(((full['points'][:,0]>=x)&(full['points'][:,0]<r)&(full['points'][:,1]>=y)&(full['points'][:,1]<b)).sum()),
   'preserved_cropped_anchors':len(crop['points']),'combined_background_anchors':int(keep.sum())})
  print(scene,i,'crop',len(crop['points']),'combined',int(keep.sum()),flush=True);del raw,pixels,rgb,full,obs
result={'original_observations_SHA256':sha(source),'method_SHA256':sha(Q/'background_layers.py'),'records':records,
 'existing_all_independent_old_challenges_and_spatial_holdout_still_retained':True,
 'seconds':time.monotonic()-clock,'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'frozen-before-final-fit.json').write_text(json.dumps(result,indent=2)+'\n');print('COMPLETE A ROI-first, B reused',flush=True)
