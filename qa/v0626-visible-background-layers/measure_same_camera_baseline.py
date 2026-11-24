"""Fair whole-join baseline; reproduce exact original24source before variant."""
from pathlib import Path
import hashlib,json,sys,time,resource
import numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path[:0]=[str(W),str(W/'qa/v0625-real-dense-correspondence'),str(W/'qa/v0613-shared-surfaces')]
from dense_evidence import project,footprint_clear
from imaging import linear,encode
from conditional_sampler import joint_gate
plan=json.loads((Q/'real-observations/frozen-background-observations-before-fit.json').read_text());rows=[];clock=time.monotonic()
def H(a):
 m=np.eye(3) if a is None else np.asarray(a,float);return np.vstack([m,[0,0,1]]) if m.shape==(2,3) else m
for scene in 'ab':
 s=plan['scenes'][scene];x,y,r,b=s['box'];h,w=b-y,r-x;folder=Q/'real-rgb-trial'/scene
 trial=json.loads((folder/'result.json').read_text());cached=np.load(W/'qa/v0607-cohort-continuity/cache'/scene/'pixels.npy',mmap_mode='r')
 domain=np.load(W/'qa/v0614-stable-geometry/exact-selection'/scene/'domain.npy')
 known=np.load(W/'qa/v0611-evidence-contract/visibility-candidate'/scene/'completed-background-visible.npy',mmap_mode='r')
 prior=np.load(W/'qa/v0610-instance-ownership/whole-instance-candidate'/scene/'eligible.npy',mmap_mode='r');shadow=np.load(s['unknown_shadow_path'],mmap_mode='r')
 allowed=np.zeros((24,h,w),bool);yy,xx=np.mgrid[y:b,x:r];p=np.column_stack([xx.ravel(),yy.ravel()]);total=np.zeros((h,w,3),np.float32);count=np.zeros((h,w),np.uint8)
 for i,row in enumerate(s['rows']):
  with np.load(row['native_exclusions']) as a:fg=a['foreground']
  dest=project(np.linalg.inv(H(row['base_source_to_main'])),p);clear=footprint_clear(fg,dest).reshape(h,w)
  allowed[i]=known[i]&prior[i]&~shadow[i]&clear
  assert int((allowed[i]&domain).sum())==trial['source_records'][i]['original_camera_baseline_domain']
  total+=np.where(allowed[i,...,None],cached[i],0);count+=allowed[i]
 old=np.asarray(Image.open(W/'qa/v0610-instance-ownership/composed-whole'/scene/'output.png'))
 baseline=linear(old[y:b,x:r]);take=domain&(count>=3);baseline[take]=total[take]/count[take,None]
 assert np.array_equal(encode(baseline),np.asarray(Image.open(folder/'camera-only-before.png'))),'The measured before must match the actual generated before'
 join=joint_gate(cached,allowed,domain,baseline)
 row={'scene':scene,'before_exact_RGBA_reproduced':True,'same24frames_masks_and_old_camera_cache':True,
  'baseline_three_source_domain_pixels':int((take&domain).sum()),'baseline_whole_join':join,'background_layers_whole_join':trial['whole_join'],
  'not_comparable_to_other_historical_fusion_recipes':True}
 rows.append(row);np.save(folder/'same-camera-baseline-allowed.npy',allowed)
 print(json.dumps(row),flush=True)
p=Q/'fair-whole-join-comparison.json';assert not p.exists();p.write_text(json.dumps({'records':rows,
 'no_new_RGB_or_mask_tuning':True,'seconds':time.monotonic()-clock,'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576},indent=2)+'\n')
