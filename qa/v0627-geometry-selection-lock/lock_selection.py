"""QA0627: exact replay of QA0626 frozen RGB trial, then per-pixel geometry selection lock.

Lock rule (no threshold changes, no RGB feathering/blur/colour/synthesis):
  * camera mode  - original camera map already has full support (>=3 eligible original sources,
                   same eligibility as the QA0626 fair baseline). Its RGB/eligibility are kept exactly.
  * mesh mode    - only where camera lacks that support AND the background-mesh candidate has it.
      strict      : mesh sources must pass the QA0626 conditional geometry gates (accepted 0.5px layer
                    and actual reverse cycle <=0.3px), all required sources present.  (= main result)
      diagnostic  : QA0626 proposal eligibility (no conditional geometry gate) - only to locate where a
                    validated mesh would matter. It does NOT satisfy the 0.5/0.3 gate and is never adopted.
  * otherwise    - unchanged camera-before value (never withdrawn by an unknown mesh value).
Outputs go only to this directory; QA0626 artefacts are read-only.
"""
from pathlib import Path
import hashlib,json,resource,sys,time
import cv2,numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1];OLD=W/'qa/v0626-visible-background-layers'
sys.path[:0]=[str(OLD),str(W),str(W/'qa/v0625-real-dense-correspondence'),str(W/'qa/v0613-shared-surfaces')]
from mesh_cache import unpack
from compiled_background_map import CompiledBackgroundMap
from dense_evidence import project,sample,footprint_clear
from imaging import linear,encode,warp_exclusion_mask
from brush_mask import rasterize_frame
from conditional_sampler import joint_gate
cv2.setNumThreads(1);clock=time.monotonic()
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
models=js(OLD/'layers-exclusive/all-models-frozen-before-evaluation.json')
evaluation=js(OLD/'geometry-exclusive/result.json');fair=js(OLD/'fair-whole-join-comparison.json')
audit_old=js(OLD/'join-maximum-eligibility-audit.json');trial=js(OLD/'real-rgb-trial/result.json')
assert models['method_SHA256']==sha(OLD/'background_layers.py') and models['compiled_map_SHA256']==sha(OLD/'compiled_background_map.py')
assert models['cache_method_SHA256']==sha(OLD/'mesh_cache.py')
windows=js(W/'qa/v0610-instance-ownership/whole-instance-candidate-fixed-windows.json');assert len(windows)==26
def load_model(record,direction):
 row=next(r for r in record['files'] if r['direction']==direction);p=OLD/row['path'];assert sha(p)==row['SHA256']
 with np.load(p) as a:return CompiledBackgroundMap(unpack(a))
def mean_image(total,count,fallback,allowed):
 out=fallback.copy();take=allowed&(count>=3);out[take]=total[take]/count[take,None];return out,take
def join_audit(pixels,eligible,domain,candidate,mode):
 """joint_gate plus eligibility at its reported maximum and missing-edge counts by pixel-mode pair."""
 j=joint_gate(pixels,eligible,domain,candidate);e=np.asarray(eligible,bool);by={}
 for axis in (0,1):
  a=(slice(None,-1),slice(None)) if axis==0 else (slice(None),slice(None,-1));b=(slice(1,None),slice(None)) if axis==0 else (slice(None),slice(1,None))
  active=domain[a]|domain[b];count=(e[(slice(None),)+a]&e[(slice(None),)+b]).sum(0)
  miss=active&(count<3);ma,mb=np.minimum(mode[a],mode[b]),np.maximum(mode[a],mode[b])
  for lo in range(3):
   for hi in range(lo,3):
    k=f'{["unsupported","camera","mesh"][lo]}-{["unsupported","camera","mesh"][hi]}';by[k]=by.get(k,0)+int((miss&(ma==lo)&(mb==hi)).sum())
 w=j['worst'];common=None
 if w:
  ax=w['axis'];xx,yy=w['xy'];y2,x2=(yy+1,xx) if ax==0 else (yy,xx+1)
  common=int((e[:,yy,xx]&e[:,y2,x2]).sum())
 j=dict(j);j['missing_edges_by_pixel_mode_pair']=by;j['common_actual_source_count_at_reported_maximum']=common
 j['maximum_has_three_source_reference']=bool(common is not None and common>=3);return j
replay={'scenes':{}};locked={'scenes':{}};failures=[]
for scene in 'ab':
 begun=time.monotonic();s=plan['scenes'][scene];x,y,r,b=s['box'];h,w=b-y,r-x;folder=Q/scene;folder.mkdir(exist_ok=False);OT=OLD/'real-rgb-trial'/scene
 domain=np.load(W/'qa/v0614-stable-geometry/exact-selection'/scene/'domain.npy');assert domain.shape==(h,w)
 water=np.load(s['water_policy_path'])[y:b,x:r]&domain
 cached=np.load(W/'qa/v0607-cohort-continuity/cache'/scene/'pixels.npy',mmap_mode='r')
 required_path=(W/'qa/v0614-stable-geometry/verified-transport/b/required.npy' if scene=='b' else W/'qa/v0608-region-cohorts/plans-local/a/protected.npy')
 required=np.load(required_path,mmap_mode='r')
 known=np.load(W/'qa/v0611-evidence-contract/visibility-candidate'/scene/'completed-background-visible.npy',mmap_mode='r')
 prior=np.load(W/'qa/v0610-instance-ownership/whole-instance-candidate'/scene/'eligible.npy',mmap_mode='r')
 shadow=np.load(s['unknown_shadow_path'],mmap_mode='r')
 frozen_pixels=np.load(OT/'candidate-pixels.npy',mmap_mode='r');frozen_allowed=np.load(OT/'candidate-allowed.npy');frozen_cond=np.load(OT/'conditional-allowed.npy')
 frozen_cam=np.load(OT/'same-camera-baseline-allowed.npy')
 yy,xx=np.mgrid[y:b,x:r];points=np.column_stack([xx.ravel(),yy.ravel()]);N=len(points)
 raw_allowed=np.zeros((24,h,w),bool);qualified=np.zeros_like(raw_allowed);cam_allowed=np.zeros_like(raw_allowed)
 candidate_sum=np.zeros((h,w,3),np.float32);qualified_sum=np.zeros_like(candidate_sum);cam_sum=np.zeros_like(candidate_sum)
 candidate_count=np.zeros((h,w),np.uint8);qualified_count=candidate_count.copy();cam_count=candidate_count.copy()
 missing_required=np.zeros((h,w),bool);qualified_missing=missing_required.copy();per_source=[]
 for i,row in enumerate(s['rows']):
  t0=time.monotonic();rawpath=Path(row['RGB']);assert rawpath.is_relative_to(W/'qa/public-v0471') and sha(rawpath)==row['RGB_SHA256']
  rgb=np.asarray(Image.open(rawpath).convert('RGB'));native=linear(rgb)
  with np.load(row['native_exclusions']) as m:fg=m['foreground'];keep=m['manual_keep']
  inv=np.linalg.inv(H(row['base_source_to_main']))
  if i==0:
   mapping=points.reshape(h,w,2).copy();geom=np.ones((h,w),bool);layers=np.zeros((h,w),np.int16);backward=None;geometry_layers={0}
  else:
   rec=next(v for v in models['records'] if v['id']==f'{scene}-00-{i:02d}')
   forward=load_model(rec,'forward');backward=load_model(rec,'backward');field=forward.rasterize([x,y,r,b])
   mapping=field['mapping'];geom=field['supported'];layers=field['layer']
   ev=next(v for v in evaluation['records'] if v['id']==rec['id']);geometry_layers={v['layer'] for v in ev['layers'] if v['accepted_conditional_geometry']}
  mapping[water]=points.reshape(h,w,2)[water];geom[water]=True
  values=np.zeros((N,3),np.float32);allow=np.zeros(N,bool);geo_ok=np.zeros(N,bool);keep_required=np.zeros(N,bool)
  for start in range(0,N,16384):
   end=min(N,start+16384);q=mapping.reshape(-1,2)[start:end];p=points[start:end]
   rawq=project(inv,q);value,valid=sample(native,rawq);fgclear=footprint_clear(fg,rawq);k=~footprint_clear(keep,rawq)
   qlocal=q-np.array([x,y])
   allowed=footprint_clear(~(np.asarray(known[i])&np.asarray(prior[i])&~np.asarray(shadow[i])),qlocal)
   good=valid&fgclear&allowed&geom.ravel()[start:end]
   values[start:end]=np.nan_to_num(value);allow[start:end]=good;keep_required[start:end]=k&np.isfinite(q).all(1)
   if i==0:g=np.ones(end-start,bool)
   else:
    reverse=backward.predict(q);cy=np.linalg.norm(reverse['mapping']-p,axis=-1)
    g=reverse['supported']&np.isfinite(cy)&(cy<=.3)&np.isin(layers.ravel()[start:end],list(geometry_layers))
   g[water.ravel()[start:end]]=True;geo_ok[start:end]=g
  values=values.reshape(h,w,3);allow=allow.reshape(h,w);geo_ok=geo_ok.reshape(h,w);values[water]=cached[i][water]
  # Exact replay against the frozen QA0626 stack.
  same_pixels=bool(np.array_equal(values,frozen_pixels[i]));same_allow=bool(np.array_equal(allow,frozen_allowed[i]));same_cond=bool(np.array_equal(allow&geo_ok,frozen_cond[i]))
  with np.load(row['native_exclusions']) as m:fgn=m['foreground']
  clear=footprint_clear(fgn,project(inv,points)).reshape(h,w);cam=np.asarray(known[i])&np.asarray(prior[i])&~np.asarray(shadow[i])&clear
  same_cam=bool(np.array_equal(cam,frozen_cam[i]))
  if not(same_pixels and same_allow and same_cond and same_cam):failures.append({'scene':scene,'source':i,'pixels':same_pixels,'allowed':same_allow,'conditional':same_cond,'camera':same_cam})
  raw_allowed[i]=allow;qualified[i]=allow&geo_ok;cam_allowed[i]=cam
  candidate_sum+=np.where(allow[...,None],values,0);candidate_count+=allow
  qualified_sum+=np.where(qualified[i][...,None],values,0);qualified_count+=qualified[i]
  cam_sum+=np.where(cam[...,None],cached[i],0);cam_count+=cam
  req=np.asarray(required[i])|keep_required.reshape(h,w);missing_required|=req&~allow;qualified_missing|=req&~qualified[i]
  per_source.append({'source':i,'replay_equal':{'pixels':same_pixels,'allowed':same_allow,'conditional':same_cond,'camera':same_cam},'seconds':time.monotonic()-t0})
  print(scene,i,'replay',per_source[-1]['replay_equal'],round(time.monotonic()-t0,2),'s',flush=True)
  if rss()>6*1024:raise RuntimeError('6GiB observation budget exceeded')
  del rgb,native,fg,keep,values
 if failures:
  save(Q/'replay-FAILED.json',{'failures':failures,'per_source':per_source});raise SystemExit('Replay of frozen QA0626 stack is not exact; stopped before lock')
 oldroi=linear(np.asarray(Image.open(W/'qa/v0610-instance-ownership/composed-whole'/scene/'output.png').convert('RGB'))[y:b,x:r])
 baseline,cam_take=mean_image(cam_sum,cam_count,oldroi,domain)
 proposal,proposal_take=mean_image(candidate_sum,candidate_count,baseline,domain&~missing_required)
 conditional,conditional_take=mean_image(qualified_sum,qualified_count,baseline,domain&~qualified_missing)
 images_equal={'camera_before':bool(np.array_equal(encode(baseline),np.asarray(Image.open(OT/'camera-only-before.png')))),
  'background_layers_proposal':bool(np.array_equal(encode(proposal),np.asarray(Image.open(OT/'background-layers-proposal-REJECTED.png')))),
  'conditional_sampling':bool(np.array_equal(encode(conditional),np.asarray(Image.open(OT/'conditional-sampling-REJECTED.png'))))}
 pixels=np.asarray(frozen_pixels)
 base_join=join_audit(cached,cam_allowed,domain,baseline,np.where(cam_take,1,0));layer_join=join_audit(pixels,raw_allowed,domain,proposal,np.where(proposal_take,2,0))
 fr=next(v for v in fair['records'] if v['scene']==scene)
 keys=['accepted','reason','missing_three_view_edges','joint_edges_measured','maximum_join_codes','worst']
 joins_equal={'camera':all(base_join[k]==fr['baseline_whole_join'][k] for k in keys),'layers':all(layer_join[k]==fr['background_layers_whole_join'][k] for k in keys)}
 for mode,j in (('camera',base_join),('layers',layer_join)):
  old=next(v for v in audit_old['rows'] if v['scene']==scene and v['mode']==mode)
  joins_equal[mode+'_worst_eligibility']=old['common_actual_source_count_at_reported_maximum']==j['common_actual_source_count_at_reported_maximum']
 # 53 original scopes, exactly as QA0626 derived them.
 oldscope=js(W/'qa/v0613-shared-surfaces/probe'/scene/'all-original-scope-coverage.json');params=js(W/'qa/v0530-public-track'/scene/'manual-corrected-request.json')
 scopes=[]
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
   scopes.append({'source':i,'world_box':world,'pixels':area,'mask':label==j})
 assert len(scopes)==len(oldscope)
 frozen_scopes=next(v for v in trial['scenes'] if v['scene']==scene)['scopes']
 scope_equal=all(fs['world_box']==sc['world_box'] and fs['three_candidate_observation_pixels']==int((sc['mask']&proposal_take).sum())
  and fs['conditional_geometry_pixels']==int((sc['mask']&conditional_take).sum()) for fs,sc in zip(frozen_scopes,scopes))
 replay['scenes'][scene]={'per_source_all_equal':True,'images_equal':images_equal,'joins_equal':joins_equal,'scopes_equal':scope_equal,
  'scope_count':len(scopes),'camera_before_join':base_join,'layers_join':layer_join,
  'camera_three_source_pixels':int((cam_take&domain).sum()),'layer_three_source_pixels':int((proposal_take&domain).sum()),
  'full_candidate_coverage_scopes':sum(int((sc['mask']&proposal_take).sum())==sc['pixels'] for sc in scopes)}
 if not(all(images_equal.values()) and all(joins_equal.values()) and scope_equal):
  save(Q/f'replay-FAILED-{scene}.json',replay['scenes'][scene]);raise SystemExit(f'Replay mismatch in scene {scene}; stopped before lock')
 print(scene,'REPLAY EXACT',json.dumps({k:replay['scenes'][scene][k] for k in ('images_equal','joins_equal','scopes_equal','scope_count')}),flush=True)
 # Selection lock.
 out={}
 for variant,(mesh_sum,mesh_count,mesh_eligible,mesh_missing) in {'strict':(qualified_sum,qualified_count,qualified,qualified_missing),
                                                                  'diagnostic_ungated':(candidate_sum,candidate_count,raw_allowed,missing_required)}.items():
  mesh_take=domain&~mesh_missing&(mesh_count>=3)
  use_mesh=mesh_take&~cam_take
  mode=np.where(cam_take,1,np.where(use_mesh,2,0)).astype(np.int8)
  result=baseline.copy();result[use_mesh]=mesh_sum[use_mesh]/mesh_count[use_mesh,None]
  stack=np.lib.format.open_memmap(folder/f'{variant}-locked-source-stack.npy',mode='w+',dtype=np.float32,shape=(24,h,w,3))
  eligible=np.zeros((24,h,w),bool)
  for i in range(24):
   stack[i]=np.where(use_mesh[...,None],pixels[i],cached[i]);eligible[i]=np.where(use_mesh,mesh_eligible[i],cam_allowed[i])
  stack.flush();j=join_audit(stack,eligible,domain,result,mode)
  withdrawn=int((cam_take&np.any(encode(result)!=encode(baseline),-1)).sum())
  assert withdrawn==0,'camera-supported content changed'
  water_same=bool(np.array_equal(encode(result)[water],encode(baseline)[water]))
  sc_rows=[]
  for sc in scopes:
   cov=int((sc['mask']&(cam_take|use_mesh)).sum())
   sc_rows.append({'source':sc['source'],'world_box':sc['world_box'],'pixels':sc['pixels'],'locked_three_source_pixels':cov,
    'camera_three_source_pixels':int((sc['mask']&cam_take).sum()),'mesh_adopted_pixels':int((sc['mask']&use_mesh).sum()),
    'whole_three_source_coverage':cov==sc['pixels'],'actual_unshadowed_background_truth_available':False,'whole_cleanup_accepted':False})
  Image.fromarray(encode(result)).save(folder/f'{variant}-locked.png');np.save(folder/f'{variant}-mode.npy',mode)
  out[variant]={'camera_supported_pixels':int((cam_take&domain).sum()),'mesh_supported_pixels':int(mesh_take.sum()),
   'mesh_adopted_pixels':int(use_mesh.sum()),'locked_three_source_pixels':int(((cam_take|use_mesh)&domain).sum()),
   'unsupported_domain_pixels':int((domain&~(cam_take|use_mesh)).sum()),'camera_content_withdrawn_pixels':withdrawn,
   'water_pixels':int(water.sum()),'water_codes_equal_camera_before':water_same,
   'changed_pixels_vs_camera_before_not_accuracy':int((np.any(encode(result)!=encode(baseline),-1)&domain).sum()),
   'whole_join':j,'scopes':sc_rows,'full_coverage_scopes':sum(r['whole_three_source_coverage'] for r in sc_rows),
   'whole_cleanup_accepted_scopes':0,'adopted_as_final':False}
  print(scene,variant,json.dumps({k:v for k,v in out[variant].items() if k not in ('scopes',)},ensure_ascii=False),flush=True)
  del stack
 Image.fromarray(encode(baseline)).save(folder/'camera-before-reproduced.png')
 locked['scenes'][scene]={**out,'seconds':time.monotonic()-begun,'peak_RSS_MiB':rss()}
 del pixels,raw_allowed,qualified,cam_allowed
save(Q/'replay-check.json',{**replay,'all_exact':True,'seconds':time.monotonic()-clock,'peak_RSS_MiB':rss()})
save(Q/'lock-result.json',{**locked,'same24frames_main0_53scopes_masks_strokes_water':True,'thresholds_lowered':False,
 'no_RGB_blur_feather_colour_or_synthesis':True,'complete_cleanup_passes':0,'runtime_updated':False,
 'seconds':time.monotonic()-clock,'peak_RSS_MiB':rss()})
print('COMPLETE',round(time.monotonic()-clock,1),'s peak',round(rss(),1),'MiB',flush=True)
