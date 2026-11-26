"""QA0628: why each frame is not an eligible source at every camera-unsupported pixel. Diagnosis only.

Camera-path eligibility (QA0626 fair baseline, unchanged here):
  eligible[i,p] = known[i,p] & prior[i,p] & ~shadow[i,p] & person_footprint_clear(fg_i, inv(H_i) p)
Reasons recorded per (gap pixel, frame) as a bit set:
  outside    - projected native point outside the frame (footprint sample invalid)
  person     - native foreground/person footprint (QA0626 *-native-exclusions.npz 'foreground')
  visibility - not in QA0611 completed-background-visible
  instance   - not in QA0610 whole-instance eligible prior (person + attached shadow instances)
  shadow     - in QA0613 unknown-shadow proposals
Independent geometry check (not an eligibility term): QA0626 mesh for the same frame passes its conditional
gates (accepted 0.5px layer, reverse cycle <=0.3px) AND agrees with the camera map within 0.5px.
False-positive evidence for an excluded frame: its camera-mapped RGB agrees within 2 codes (max channel)
with EVERY currently eligible frame and with >=3 other frames in total, AND the geometry check passes.
Nothing here changes any eligibility, mask or threshold.
"""
from pathlib import Path
import hashlib,json,resource,sys,time
import cv2,numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1];OLD=W/'qa/v0626-visible-background-layers'
sys.path[:0]=[str(OLD),str(W),str(W/'qa/v0625-real-dense-correspondence'),str(W/'qa/v0613-shared-surfaces')]
from mesh_cache import unpack
from compiled_background_map import CompiledBackgroundMap
from dense_evidence import project,sample
from imaging import linear,encode,warp_exclusion_mask
from brush_mask import rasterize_frame
from conditional_sampler import codes
cv2.setNumThreads(1);clock=time.monotonic()
REASONS=['outside','person','visibility','instance','shadow'];BIT={r:1<<k for k,r in enumerate(REASONS)}
def sha(p):
 with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def js(p):return json.loads(Path(p).read_text())
def save(path,value):
 path=Path(path);assert not path.exists(),path;path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
def rss():return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576
def H(a):
 x=np.eye(3) if a is None else np.asarray(a,float)
 return np.vstack([x,[0,0,1]]) if x.shape==(2,3) else x
plan=js(OLD/'real-observations/frozen-background-observations-before-fit.json')
models=js(OLD/'layers-exclusive/all-models-frozen-before-evaluation.json');evaluation=js(OLD/'geometry-exclusive/result.json')
assert models['method_SHA256']==sha(OLD/'background_layers.py') and models['compiled_map_SHA256']==sha(OLD/'compiled_background_map.py')
def load_model(record,direction):
 row=next(r for r in record['files'] if r['direction']==direction);p=OLD/row['path'];assert sha(p)==row['SHA256']
 with np.load(p) as a:return CompiledBackgroundMap(unpack(a))
summary={'reasons':REASONS,'scenes':{}}
for scene in 'ab':
 begun=time.monotonic();s=plan['scenes'][scene];x,y,r,b=s['box'];h,w=b-y,r-x;folder=Q/scene;folder.mkdir(exist_ok=False);OT=OLD/'real-rgb-trial'/scene
 domain=np.load(W/'qa/v0614-stable-geometry/exact-selection'/scene/'domain.npy')
 paths={'visibility':W/'qa/v0611-evidence-contract/visibility-candidate'/scene/'completed-background-visible.npy',
        'instance':W/'qa/v0610-instance-ownership/whole-instance-candidate'/scene/'eligible.npy','shadow':Path(s['unknown_shadow_path']),
        'camera_RGB_cache':W/'qa/v0607-cohort-continuity/cache'/scene/'pixels.npy'}
 known=np.load(paths['visibility'],mmap_mode='r');prior=np.load(paths['instance'],mmap_mode='r');shadow=np.load(paths['shadow'],mmap_mode='r')
 cached=np.load(paths['camera_RGB_cache'],mmap_mode='r');frozen_cam=np.load(OT/'same-camera-baseline-allowed.npy')
 cam_count=frozen_cam.sum(0);gap=domain&(cam_count<3);gy,gx=np.nonzero(gap);G=len(gy)
 pts=np.column_stack([gx+x,gy+y]).astype(np.float64)
 bits=np.zeros((24,G),np.uint8);eligible=np.zeros((24,G),bool);geom=np.zeros((24,G),bool);rgb=np.zeros((24,G,3),np.float32);finite=np.zeros((24,G),bool)
 mask_versions=[]
 for i,row in enumerate(s['rows']):
  inv=np.linalg.inv(H(row['base_source_to_main']));assert sha(row['native_exclusions'])==row['native_exclusions_SHA256']
  with np.load(row['native_exclusions']) as m:fg=m['foreground']
  val,valid=sample(np.asarray(fg,np.float32),project(inv,pts))
  bits[i]|=np.where(~valid,BIT['outside'],0).astype(np.uint8)
  bits[i]|=np.where(valid&(val!=0),BIT['person'],0).astype(np.uint8)
  bits[i]|=np.where(~np.asarray(known[i])[gy,gx],BIT['visibility'],0).astype(np.uint8)
  bits[i]|=np.where(~np.asarray(prior[i])[gy,gx],BIT['instance'],0).astype(np.uint8)
  bits[i]|=np.where(np.asarray(shadow[i])[gy,gx],BIT['shadow'],0).astype(np.uint8)
  eligible[i]=frozen_cam[i][gy,gx]
  assert np.array_equal(eligible[i],bits[i]==0),f'reason bits must reproduce frozen eligibility {scene}{i}'
  v=np.asarray(cached[i])[gy,gx];rgb[i]=np.nan_to_num(v);finite[i]=np.isfinite(v).all(-1)
  if i==0:geom[i]=True
  else:
   rec=next(v for v in models['records'] if v['id']==f'{scene}-00-{i:02d}')
   fwd=load_model(rec,'forward').predict(pts);bwd=load_model(rec,'backward')
   ev=next(v for v in evaluation['records'] if v['id']==rec['id']);layers={v['layer'] for v in ev['layers'] if v['accepted_conditional_geometry']}
   q=fwd['mapping'];rev=bwd.predict(q);cy=np.linalg.norm(rev['mapping']-pts,axis=-1);agree=np.linalg.norm(q-pts,axis=-1)
   lay=fwd['layer']
   geom[i]=fwd['supported']&rev['supported']&np.isfinite(cy)&(cy<=.3)&np.isin(lay,list(layers))&np.isfinite(agree)&(agree<=.5)
  mask_versions.append({'source':i,'native_exclusions':row['native_exclusions'],'native_exclusions_SHA256':row['native_exclusions_SHA256'],
   'native_exclusion_inputs':row['original_mask_inputs']})
 # Agreement in sRGB codes, max channel, between every pair of frames at each gap pixel.
 c=codes(rgb);agree=np.ones((24,24,G),bool)
 for i in range(24):agree[i]=(np.abs(c[i][None]-c).max(-1)<=2)&finite[i][None]&finite
 n_eligible=eligible.sum(0)
 fp=np.zeros((24,G),bool)
 for i in range(24):
  others=agree[i].copy();others[i]=False
  with_all_eligible=np.all(~eligible|others,axis=0)
  fp[i]=(~eligible[i])&finite[i]&with_all_eligible&(others.sum(0)>=3)&geom[i]
 sole={rname:(bits==BIT[rname]) for rname in REASONS}
 rows={}
 for rname in REASONS:
  any_r=(bits&BIT[rname])!=0
  rows[rname]={'pair_count_any':int(any_r.sum()),'pair_count_sole_reason':int(sole[rname].sum()),
   'gap_pixels_with_reason_on_any_frame':int(any_r.any(0).sum()),
   'gap_pixels_reaching3_if_reason_false_positive':int(((n_eligible+sole[rname].sum(0))>=3).sum()),
   'gap_pixels_reaching3_with_evidence_backed_sole_frames':int(((n_eligible+(sole[rname]&fp).sum(0))>=3).sum()),
   'sole_pairs_with_false_positive_evidence':int((sole[rname]&fp).sum()),
   'sole_pairs_geometry_fail':int((sole[rname]&~geom).sum())}
 # Explicit true-occlusion-consistent count: sole-reason frame disagrees (>2 codes) with at least one eligible frame.
 for rname in REASONS:
  count=0
  for i in range(24):
   bad=np.any(eligible&~agree[i],axis=0)  # disagrees with some eligible frame
   count+=int((sole[rname][i]&finite[i]&bad).sum())
  rows[rname]['sole_pairs_rgb_disagree_with_an_eligible_frame']=count
 popcount=np.zeros_like(bits)
 for k in range(len(REASONS)):popcount+=(bits>>k)&1
 combos={}
 for v,cnt in zip(*np.unique(bits[bits!=0],return_counts=True)):
  combos['+'.join(r for r in REASONS if v&BIT[r])]=int(cnt)
 # Best single reason per pixel (for overlay and per-target listing).
 resolves=np.stack([(n_eligible+sole[rn].sum(0))>=3 for rn in REASONS])
 best=np.full(G,-1,np.int8)
 for k,rn in enumerate(REASONS):
  pick=(best<0)&resolves[k];best[pick]=k
 # Prefer the reason contributing most sole frames when several resolve.
 solecounts=np.stack([sole[rn].sum(0) for rn in REASONS]);multi_ok=resolves.sum(0)>1
 best[multi_ok]=np.argmax(np.where(resolves,solecounts,-1),axis=0)[multi_ok]
 np.savez_compressed(folder/'gap-exclusion-bits.npz',gy=gy,gx=gx,bits=bits,eligible=eligible,geometry=geom,false_positive_evidence=fp,best_single_reason=best)
 # 53 targets exactly as QA0626 derived them.
 oldscope=js(W/'qa/v0613-shared-surfaces/probe'/scene/'all-original-scope-coverage.json');params=js(W/'qa/v0530-public-track'/scene/'manual-corrected-request.json')
 gapindex=-np.ones((h,w),np.int64);gapindex[gy,gx]=np.arange(G);targets=[]
 for i in range(24):
  pair=[]
  for root in [W/'qa/v0604-temporal-completion/reobserved',W/'qa/v0611-evidence-contract/context-observation']:
   a=np.asarray(Image.open(root/scene/f'{i:02d}.png'))>0;a=rasterize_frame(params['remove_brush'],params['ids'][i],a.shape,base=a)
   pair.append(warp_exclusion_mask(a,s['rows'][i]['base_source_to_main'],a.shape)[y:b,x:r])
  _,label,stats,_=cv2.connectedComponentsWithStats((pair[0]&pair[1]).astype(np.uint8),8)
  for j in range(1,len(stats)):
   lx,ly,lw,lh,area=map(int,stats[j])
   if area<1000:continue
   world=[lx+x,ly+y,lx+lw+x,ly+lh+y];assert any(v['source']==i and v['world_box']==world and v['pixels']==area for v in oldscope)
   idx=gapindex[label==j];idx=idx[idx>=0]
   per={rn:int(((n_eligible[idx]+sole[rn][:,idx].sum(0))>=3).sum()) for rn in REASONS}
   per_ev={rn:int(((n_eligible[idx]+(sole[rn]&fp)[:,idx].sum(0))>=3).sum()) for rn in REASONS}
   targets.append({'scene':scene,'source':i,'world_box':world,'pixels':area,'gap_pixels':int(len(idx)),
    'gap_with_1_eligible':int((n_eligible[idx]==1).sum()),'gap_with_2_eligible':int((n_eligible[idx]==2).sum()),
    'resolved_if_single_reason_false_positive':per,'resolved_with_evidence_backed_frames':per_ev,
    'best_single_reason':max(per,key=per.get) if len(idx) else None,
    'remaining_after_best_single_reason':int(len(idx)-max(per.values())) if len(idx) else 0,
    'whole_cleanup_accepted':False})
 assert len(targets)==len(oldscope)
 summary['scenes'][scene]={'gap_pixels':G,'gap_eligible_histogram':{str(k):int((n_eligible==k).sum()) for k in range(3)},
  'per_reason':rows,'reason_combinations_pairs':combos,'excluded_pairs':int((bits!=0).sum()),
  'excluded_pairs_with_multiple_reasons':int((popcount>1).sum()),
  'gap_pixels_resolvable_by_some_single_reason':int(resolves.any(0).sum()),
  'gap_pixels_needing_two_or_more_reasons':int((~resolves.any(0)).sum()),
  'mask_paths':{k:str(v) for k,v in paths.items()},'mask_SHA256':{k:sha(v) for k,v in paths.items()},
  'per_source_mask_versions':mask_versions,'targets':targets,'seconds':time.monotonic()-begun,'peak_RSS_MiB':rss()}
 print(scene,json.dumps({k:summary['scenes'][scene][k] for k in ('gap_pixels','gap_eligible_histogram','per_reason','gap_pixels_resolvable_by_some_single_reason','gap_pixels_needing_two_or_more_reasons')}),flush=True)
save(Q/'exclusion-audit.json',{**summary,'diagnosis_only_no_eligibility_changed':True,'thresholds_lowered':False,
 'seconds':time.monotonic()-clock,'peak_RSS_MiB':rss()})
print('COMPLETE',round(time.monotonic()-clock,1),'s',round(rss(),1),'MiB',flush=True)
