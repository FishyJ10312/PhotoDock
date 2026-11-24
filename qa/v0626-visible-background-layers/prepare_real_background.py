"""Native visible-background anchors for all unchanged public A/B24frames."""
from pathlib import Path
import json,hashlib,resource,sys,time
import cv2,numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path[:0]=[str(W/'qa/v0615-native-background-context'),str(W/'qa/v0614-stable-geometry'),str(W/'qa/v0613-shared-surfaces'),str(W)]
from brush_mask import rasterize_frame
from imaging import read_rgb
from native_context import observe_context
from verified_inputs import verify_scene
cv2.setNumThreads(1);clock=time.monotonic();sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
assert (Q/'controls-expanded/result.json').exists()
protocol=json.loads((Q/'knot-coverage-correction.json').read_text());assert protocol['method_SHA256']==sha(Q/'background_layers.py')
dest=Q/'real-observations';dest.mkdir(exist_ok=False)
root=W/'qa/v0625-real-dense-correspondence';reference_plan=json.loads((root/'fixed-plan-before-inference.json').read_text())
identities={s:verify_scene(s,compiled=True)['fingerprint'] for s in 'ab'}
previous=json.loads((root/'observation-challenges-before-evaluation.json').read_text())
assert identities==previous['prior_A_B_input_fingerprints']
plan={'method_SHA256':sha(Q/'background_layers.py'),'control_inputs_and_model_frozen_before_real':True,
 'input_fingerprints':identities,'known_real_development_not_blind':True,
 'all_original24frames_order_main0_brush_and53scopes26windows_unchanged':True,
 'no_foreground_dense_flow_or_private_RGB_or_training':True,'scenes':{},'seconds':None}
for scene in 'ab':
 folder=dest/scene;folder.mkdir();meta_path=W/'qa/v0607-cohort-continuity/cache'/scene/'meta.json'
 meta=json.loads(meta_path.read_text());box=meta['box'];x,y,r,b=box
 request=W/'qa/v0608-region-cohorts/composed-pinned'/scene/'request.json';params=json.loads(request.read_text());brush=params['remove_brush']
 unknown_path=W/'qa/v0613-shared-surfaces/probe'/scene/'unknown-shadow-proposals.npy';unknown=np.load(unknown_path,mmap_mode='r')
 known=np.load(W/'qa/v0611-evidence-contract/visibility-candidate'/scene/'completed-background-visible.npy',mmap_mode='r')
 eligible=np.load(W/'qa/v0610-instance-ownership/whole-instance-candidate'/scene/'eligible.npy',mmap_mode='r')
 shape=Image.open(meta['sources'][0]['path']).size[::-1]
 water=np.zeros(shape,bool)
 if scene=='b':water=np.load(W/'qa/v0616-visible-background-surfaces/roles-converged/labels.npy')==4
 water_path=folder/'water-policy.npy';np.save(water_path,water)
 water_distance=cv2.distanceTransform((~water).astype(np.uint8),cv2.DIST_L2,5)
 record={'meta_path':str(meta_path),'meta_SHA256':sha(meta_path),'request_path':str(request),'request_SHA256':sha(request),
  'box':box,'shape':list(shape),'water_policy_path':str(water_path),'water_policy_SHA256':sha(water_path),
  'water_source_is_prior_content_atlas_not_new_semantic_truth':True,'unknown_shadow_path':str(unknown_path),
  'unknown_shadow_SHA256':sha(unknown_path),'rows':[]}
 for i in range(24):
  begun=time.monotonic();native=Path(meta['sources'][i]['path']);assert native.is_relative_to(W/'qa/public-v0471')
  assert sha(native)==meta['sources'][i]['sha256'];asset=params['ids'][i]
  p0=W/'qa/v0608-region-cohorts/composed-pinned'/scene/'library/brush-tracks'/brush['tracking']['id']/(asset+'.mask.png')
  masks=[p0,W/'qa/v0604-temporal-completion/reobserved'/scene/f'{i:02d}.png',W/'qa/v0611-evidence-contract/context-observation'/scene/f'{i:02d}.png']
  exclusion=np.zeros(shape,bool)
  for p in masks:exclusion|=rasterize_frame(brush,asset,shape,base=np.asarray(Image.open(p))>0)
  keep=~rasterize_frame(brush,asset,shape,base=np.ones(shape,bool))
  maskpath=folder/f'{i:02d}-native-exclusions.npz';np.savez_compressed(maskpath,foreground=exclusion,manual_keep=keep)
  base=meta['recipe']['transforms'][i]
  if scene=='b':
   source=W/'qa/v0615-native-background-context/balanced-observations/full'/f'{i:02d}.npz'
   with np.load(source) as data:obs={k:data[k] for k in data.files}
   upstream={'path':str(source),'SHA256':sha(source),'unchanged_native_previous_observations':True}
  else:
   rgb=read_rgb(native,4000);shadow=np.zeros(shape,bool);shadow[y:b,x:r]=unknown[i]
   result=observe_context(rgb,exclusion|keep,None if base is None else np.asarray(base),shadow,
       np.asarray(known[i])&eligible[i]&~unknown[i],box)
   obs={k:v for k,v in result['observation'].items() if isinstance(v,np.ndarray)}
   upstream={'native_source_previously_frozen':True};del rgb,result,shadow
  points=obs['points'];inside=(points[:,0]>=0)&(points[:,0]<shape[1])&(points[:,1]>=0)&(points[:,1]<shape[0])
  ix=np.clip(np.rint(points[:,0]).astype(int),0,shape[1]-1);iy=np.clip(np.rint(points[:,1]).astype(int),0,shape[0]-1)
  # Entire descriptor footprint, not just a water/nonwater centre.
  select=inside&(water_distance[iy,ix]>obs['footprints']+1)
  before_count=len(points)
  for name in ['points','descriptors','footprints','stream']:
   if name in obs:obs[name]=obs[name][select]
  obs['visible']=obs['visible']&~water
  target=folder/f'{i:02d}.npz';np.savez_compressed(target,**obs)
  record['rows'].append({'frame':i,'RGB':str(native),'RGB_SHA256':meta['sources'][i]['sha256'],
   'base_source_to_main':base,'native_exclusions':str(maskpath),'native_exclusions_SHA256':sha(maskpath),
   'original_mask_inputs':{str(p):sha(p) for p in masks},'observation':str(target),'observation_SHA256':sha(target),
   'upstream':upstream,'anchors_before_water_policy':before_count,'background_anchor_footprints':int(select.sum()),
   'water_footprints_not_used_to_fit_rigid_motion':int((~select).sum()),'seconds':time.monotonic()-begun})
  print(scene,i,'anchors',int(select.sum()),'seconds',round(time.monotonic()-begun,3),flush=True)
  del obs,exclusion,keep
 plan['scenes'][scene]=record
plan['seconds']=time.monotonic()-clock;plan['peak_RSS_MiB']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576
assert {s:verify_scene(s,compiled=True)['fingerprint'] for s in 'ab'}==identities
(dest/'frozen-background-observations-before-fit.json').write_text(json.dumps(plan,indent=2)+'\n')
print('COMPLETE48 native background observations',round(plan['seconds'],3),'seconds',flush=True)
