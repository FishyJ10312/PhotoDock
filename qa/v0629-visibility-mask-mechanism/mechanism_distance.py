"""QA0629 step 1b: are the semantic-blocked green pairs inside the QA0603 person-mask dilation ring?

QA0603 PersonMasker.predict: prob>0.2, square dilation radius round(0.008*long side) (A: 31px, B: 15px),
plus rider-vehicle masks and 2-12px local refinements; then warp_exclusion_mask (any touched sample).
For each green (gap pixel, frame) pair blocked by semantic[i], measure the chessboard distance (matches a
square kernel) to the nearest pixel outside semantic[i]. <= radius+1 means the pixel can be explained by the
dilation margin alone; larger means it lies in the mask's interior (model core or vehicle mask).
Also the distance to the QA0626 native foreground footprint warped to the main frame. Read-only.
"""
from pathlib import Path
import json,resource,sys,time
import cv2,numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1];OLD=W/'qa/v0626-visible-background-layers'
sys.path[:0]=[str(W)]
from imaging import warp_exclusion_mask
clock=time.monotonic();plan=json.loads((OLD/'real-observations/frozen-background-observations-before-fit.json').read_text())
out={}
for key,radius in (('a',31),('b',15)):
 z=np.load(Q/f'{key}-mechanism-terms.npz');terms,green=z['terms'],z['green_pairs']
 g=np.load(W/'qa/v0628-source-exclusion-audit'/key/'gap-exclusion-bits.npz');gy,gx=g['gy'],g['gx']
 sem=np.load(W/'qa/v0609-surface-consensus/semantic-motion'/key/'semantic.npy',mmap_mode='r');s=plan['scenes'][key];x,y,r,b=s['box']
 blocked=green&terms[1];dist_sem=[];dist_fg=[];rows=[]
 for i in range(24):
  sel=np.flatnonzero(blocked[i])
  if not len(sel):continue
  m=np.asarray(sem[i]).astype(np.uint8)
  d=cv2.distanceTransform(m,cv2.DIST_C,3)  # chessboard distance to nearest non-semantic pixel
  with np.load(s['rows'][i]['native_exclusions']) as e:fg=e['foreground']
  fgm=warp_exclusion_mask(fg,s['rows'][i]['base_source_to_main'],fg.shape)[y:b,x:r]
  dfg=cv2.distanceTransform((~fgm).astype(np.uint8),cv2.DIST_C,3)
  ds=d[gy[sel],gx[sel]];df=dfg[gy[sel],gx[sel]];dist_sem.append(ds);dist_fg.append(df)
  rows.append({'frame':i,'pairs':int(len(sel)),'within_dilation_ring':int((ds<=radius+1).sum()),'interior':int((ds>radius+1).sum()),
   'median_distance_to_native_foreground_px':float(np.median(df))})
 ds=np.concatenate(dist_sem) if dist_sem else np.zeros(0);df=np.concatenate(dist_fg) if dist_fg else np.zeros(0)
 out[key]={'dilation_radius_px':radius,'semantic_blocked_green_pairs':int(len(ds)),'within_dilation_ring':int((ds<=radius+1).sum()),
  'interior_beyond_ring':int((ds>radius+1).sum()),'distance_to_semantic_edge_quantiles':np.quantile(ds,[0,.1,.5,.9,1]).tolist() if len(ds) else None,
  'distance_to_native_foreground_quantiles':np.quantile(df,[0,.1,.5,.9,1]).tolist() if len(df) else None,
  'native_foreground_within_radius':int((df<=radius).sum()),'per_frame':rows}
 print(key,json.dumps({k:v for k,v in out[key].items() if k!='per_frame'}),flush=True)
p=Q/'mechanism-distance.json';assert not p.exists()
p.write_text(json.dumps({'scenes':out,'seconds':time.monotonic()-clock,'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576},indent=2)+'\n')
