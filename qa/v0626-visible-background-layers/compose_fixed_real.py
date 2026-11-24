"""24original frames, coherent background meshes, explicit rejected RGB trial."""
from pathlib import Path
import hashlib,json,resource,sys,time
import cv2,numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path[:0]=[str(Q),str(W),str(W/'qa/v0625-real-dense-correspondence'),str(W/'qa/v0613-shared-surfaces')]
from mesh_cache import unpack
from compiled_background_map import CompiledBackgroundMap
from dense_evidence import project,sample,footprint_clear
from imaging import linear,encode,warp_exclusion_mask
from brush_mask import rasterize_frame
from conditional_sampler import joint_gate
cv2.setNumThreads(1);sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest();clock=time.monotonic()
plan=json.loads((Q/'real-observations/frozen-background-observations-before-fit.json').read_text())
models=json.loads((Q/'layers-exclusive/all-models-frozen-before-evaluation.json').read_text())
evaluation=json.loads((Q/'geometry-exclusive/result.json').read_text())
assert models['method_SHA256']==sha(Q/'background_layers.py') and models['compiled_map_SHA256']==sha(Q/'compiled_background_map.py')
dest=Q/'real-rgb-trial';dest.mkdir(exist_ok=False);all_scenes=[]
(dest/'protocol-before-RGB.json').write_text(json.dumps({'models_SHA256':sha(Q/'layers-exclusive/all-models-frozen-before-evaluation.json'),
 'geometry_evaluation_SHA256':sha(Q/'geometry-exclusive/result.json'),'same_all24frames_order_main0_original_domain_keeps_and53scopes':True,
 'diagnostic_comparison':'camera-only versus background-layer maps with same source masks and24frames; additionally retain actual prior research export',
 'water':'original camera-observed pixel cache and identical masks; no static-flow warp or frozen-reference substitution',
 'no_RGB_blur_feather_inpaint_or_exposure_edit':True,'not_deployment_or_complete_removal_proof':True},indent=2)+'\n')
def H(a):
 x=np.eye(3) if a is None else np.asarray(a,float)
 return np.vstack([x,[0,0,1]]) if x.shape==(2,3) else x
def load_model(record,direction):
 row=next(r for r in record['files'] if r['direction']==direction);p=Q/row['path'];assert sha(p)==row['SHA256']
 with np.load(p) as a:return CompiledBackgroundMap(unpack(a))
def mean_image(total,count,fallback,allowed):
 out=fallback.copy();take=allowed&(count>=3);out[take]=total[take]/count[take,None];return out,take
for scene in 'ab':
 begun=time.monotonic();s=plan['scenes'][scene];folder=dest/scene;folder.mkdir();box=s['box'];x,y,r,b=box;h,w=b-y,r-x
 domain=np.load(W/'qa/v0614-stable-geometry/exact-selection'/scene/'domain.npy');assert domain.shape==(h,w)
 water_full=np.load(s['water_policy_path']);water=water_full[y:b,x:r]&domain
 cached=np.load(W/'qa/v0607-cohort-continuity/cache'/scene/'pixels.npy',mmap_mode='r')
 required_path=(W/'qa/v0614-stable-geometry/verified-transport/b/required.npy' if scene=='b' else W/'qa/v0608-region-cohorts/plans-local/a/protected.npy')
 required=np.load(required_path,mmap_mode='r')
 known=np.load(W/'qa/v0611-evidence-contract/visibility-candidate'/scene/'completed-background-visible.npy',mmap_mode='r')
 prior=np.load(W/'qa/v0610-instance-ownership/whole-instance-candidate'/scene/'eligible.npy',mmap_mode='r')
 shadow=np.load(s['unknown_shadow_path'],mmap_mode='r')
 yy,xx=np.mgrid[y:b,x:r];points=np.column_stack([xx.ravel(),yy.ravel()]);N=len(points)
 pixels=np.lib.format.open_memmap(folder/'candidate-pixels.npy',mode='w+',dtype=np.float32,shape=(24,h,w,3))
 raw_allowed=np.zeros((24,h,w),bool);qualified=np.zeros_like(raw_allowed)
 base_sum=np.zeros((h,w,3),np.float32);candidate_sum=np.zeros_like(base_sum);qualified_sum=np.zeros_like(base_sum)
 base_count=np.zeros((h,w),np.uint8);candidate_count=base_count.copy();qualified_count=base_count.copy()
 missing_required=np.zeros((h,w),bool);qualified_missing=missing_required.copy();source_records=[]
 for i,row in enumerate(s['rows']):
  t0=time.monotonic();rawpath=Path(row['RGB']);assert rawpath.is_relative_to(W/'qa/public-v0471') and sha(rawpath)==row['RGB_SHA256']
  rgb=np.asarray(Image.open(rawpath).convert('RGB'));native=linear(rgb)
  with np.load(row['native_exclusions']) as m:fg=m['foreground'];keep=m['manual_keep']
  inv=np.linalg.inv(H(row['base_source_to_main']))
  if i==0:
   mapping=points.reshape(h,w,2).copy();geom=np.ones((h,w),bool);layers=np.zeros((h,w),np.int16);backward=None;geometry_layers={0}
  else:
   rec=next(v for v in models['records'] if v['id']==f'{scene}-00-{i:02d}')
   forward=load_model(rec,'forward');backward=load_model(rec,'backward');field=forward.rasterize(box)
   mapping=field['mapping'];geom=field['supported'];layers=field['layer']
   ev=next(v for v in evaluation['records'] if v['id']==rec['id']);geometry_layers={v['layer'] for v in ev['layers'] if v['accepted_conditional_geometry']}
  # Explicit continuous-water policy, never inherited from a foreground field.
  mapping[water]=points.reshape(h,w,2)[water];geom[water]=True
  values=np.zeros((N,3),np.float32);allow=np.zeros(N,bool);base_allow=np.zeros(N,bool);geo_ok=np.zeros(N,bool);keep_required=np.zeros(N,bool)
  cycle_max=0.;cycle_observed=0
  for start in range(0,N,16384):
   end=min(N,start+16384);q=mapping.reshape(-1,2)[start:end];p=points[start:end]
   rawq=project(inv,q);rawp=project(inv,p)
   value,valid=sample(native,rawq);fgclear=footprint_clear(fg,rawq);k=~footprint_clear(keep,rawq)
   qlocal=q-np.array([x,y]);plocal=p-np.array([x,y])
   allowed=footprint_clear(~(np.asarray(known[i])&np.asarray(prior[i])&~np.asarray(shadow[i])),qlocal)
   ba=footprint_clear(~(np.asarray(known[i])&np.asarray(prior[i])&~np.asarray(shadow[i])),plocal)&footprint_clear(fg,rawp)
   good=valid&fgclear&allowed&geom.ravel()[start:end]
   value=np.nan_to_num(value);values[start:end]=value
   allow[start:end]=good;base_allow[start:end]=ba;keep_required[start:end]=k&np.isfinite(q).all(1)
   if i==0:g=np.ones(end-start,bool)
   else:
    reverse=backward.predict(q);cy=np.linalg.norm(reverse['mapping']-p,axis=-1)
    g=reverse['supported']&np.isfinite(cy)&(cy<=.3)&np.isin(layers.ravel()[start:end],list(geometry_layers))
    finite=np.isfinite(cy)
    if finite.any():cycle_max=max(cycle_max,float(cy[finite].max()));cycle_observed+=int(finite.sum())
   g[water.ravel()[start:end]]=True # Existing camera policy, not new rigid certification.
   geo_ok[start:end]=g
  values=values.reshape(h,w,3);allow=allow.reshape(h,w);ba=base_allow.reshape(h,w);geo_ok=geo_ok.reshape(h,w)
  values[water]=cached[i][water] # Exactly the original observed linear RGB, no resampled water flow.
  raw_allowed[i]=allow;qualified[i]=allow&geo_ok;pixels[i]=values
  base_sum+=np.where(ba[...,None],cached[i],0);base_count+=ba
  candidate_sum+=np.where(allow[...,None],values,0);candidate_count+=allow
  qualified_sum+=np.where((allow&geo_ok)[...,None],values,0);qualified_count+=allow&geo_ok
  req=np.asarray(required[i])|keep_required.reshape(h,w)
  missing_required|=req&~allow;qualified_missing|=req&~(allow&geo_ok)
  source_records.append({'source':i,'topology_supported_domain':int((geom&domain).sum()),'candidate_observations_domain':int((allow&domain).sum()),
   'conditionally_geometry_qualified_domain':int((qualified[i]&domain).sum()),'original_camera_baseline_domain':int((ba&domain).sum()),
   'water_observed_RGB_equal_frozen_camera':bool(np.array_equal(values[water],cached[i][water])),
   'actual_reverse_cycle_observed':cycle_observed,'actual_reverse_cycle_max':cycle_max if cycle_observed else None,
   'seconds':time.monotonic()-t0})
  print(scene,i,'proposal',source_records[-1]['candidate_observations_domain'],'qualified',source_records[-1]['conditionally_geometry_qualified_domain'],'seconds',round(time.monotonic()-t0,3),flush=True)
  if resource.getrusage(resource.RUSAGE_SELF).ru_maxrss>3*1024**3:raise RuntimeError('Observed3GiB memory budget exceeded; preserve incomplete trial')
  del rgb,native,fg,keep,values
 pixels.flush();np.save(folder/'candidate-allowed.npy',raw_allowed);np.save(folder/'conditional-allowed.npy',qualified)
 oldpath=W/'qa/v0610-instance-ownership/composed-whole'/scene/'output.png';oldfull=np.asarray(Image.open(oldpath).convert('RGB'));oldroi=linear(oldfull[y:b,x:r])
 baseline,base_take=mean_image(base_sum,base_count,oldroi,domain)
 proposal,proposal_take=mean_image(candidate_sum,candidate_count,baseline,domain&~missing_required)
 conditional,conditional_take=mean_image(qualified_sum,qualified_count,baseline,domain&~qualified_missing)
 Image.fromarray(encode(baseline)).save(folder/'camera-only-before.png')
 Image.fromarray(encode(proposal)).save(folder/'background-layers-proposal-REJECTED.png')
 Image.fromarray(encode(conditional)).save(folder/'conditional-sampling-REJECTED.png')
 # Keep the actual prior final file. No partial adoption can masquerade as success.
 final=folder/'final-keeps-prior.png';Image.fromarray(oldfull).save(final)
 assert np.array_equal(np.asarray(Image.open(final)),oldfull)
 join=joint_gate(pixels,raw_allowed,domain,proposal)
 assert np.array_equal(encode(proposal)[water],encode(baseline)[water]),'Water must use the same camera samples and eligibility in both modes'
 scope_rows=[];oldscope=json.loads((W/'qa/v0613-shared-surfaces/probe'/scene/'all-original-scope-coverage.json').read_text())
 params=json.loads((W/'qa/v0530-public-track'/scene/'manual-corrected-request.json').read_text())
 for i in range(24):
  pair=[]
  for root in [W/'qa/v0604-temporal-completion/reobserved',W/'qa/v0611-evidence-contract/context-observation']:
   a=np.asarray(Image.open(root/scene/f'{i:02d}.png'))>0;a=rasterize_frame(params['remove_brush'],params['ids'][i],a.shape,base=a)
   pair.append(warp_exclusion_mask(a,s['rows'][i]['base_source_to_main'],a.shape)[y:b,x:r])
  _,label,stats,_=cv2.connectedComponentsWithStats((pair[0]&pair[1]).astype(np.uint8),8)
  for j in range(1,len(stats)):
   lx,ly,lw,lh,area=map(int,stats[j])
   if area<1000:continue
   world=[lx+x,ly+y,lx+lw+x,ly+lh+y];oldrow=next(v for v in oldscope if v['source']==i and v['world_box']==world and v['pixels']==area)
   mask=label==j;coverage=mask&proposal_take;qualified_coverage=mask&conditional_take
   scope_rows.append({'source':i,'world_box':world,'pixels':area,'same_original_scope_identity':True,
    'three_candidate_observation_pixels':int(coverage.sum()),'conditional_geometry_pixels':int(qualified_coverage.sum()),
    'whole_candidate_coverage':bool(coverage.sum()==area),'actual_unshadowed_background_truth_available':False,'whole_cleanup_accepted':False})
 assert len(scope_rows)==len(oldscope)
 changed=np.any(encode(proposal)!=encode(baseline),axis=-1)
 result={'scene':scene,'same_original24frames':True,'domain_pixels':int(domain.sum()),'original_scope_count':len(scope_rows),'scopes':scope_rows,
  'candidate_three_source_pixels':int((proposal_take&domain).sum()),'conditional_geometry_three_source_pixels':int((conditional_take&domain).sum()),
  'domain_missing_three_candidate_sources_or_required_source':int((domain&~proposal_take).sum()),
  'changed_pixels_not_accuracy':int((changed&domain).sum()),'water_pixels':int(water.sum()),'water_before_after_codes_equal':True,
  'whole_join':join,'actual_unshadowed_source_truth_established':False,'complete_body_shadow_removal_pass':False,
  'final_original_research_pixels_unchanged':True,'actual_prior_final_SHA256':sha(oldpath),'source_records':source_records,
  'seconds':time.monotonic()-begun,'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
 (folder/'result.json').write_text(json.dumps(result,indent=2)+'\n');all_scenes.append(result)
 del pixels,raw_allowed,qualified,candidate_sum,qualified_sum,base_sum,oldfull,oldroi,baseline,proposal,conditional
result={'scenes':all_scenes,'full_original_scopes':sum(s['original_scope_count'] for s in all_scenes),
 'no_complete_cleanup_or_release_pass':True,'no_runtime_update_or_original_edits':True,'seconds':time.monotonic()-clock,
 'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n');print('COMPLETE same53scopes actual24frame RGB trial, rejected',flush=True)
