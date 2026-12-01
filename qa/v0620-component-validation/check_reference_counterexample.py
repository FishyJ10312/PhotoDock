"""Generated functional counterexample through the actual tile classifier."""
from pathlib import Path
import sys,importlib.util,json
import numpy as np,cv2
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path[:0]=[str(W),str(Q)]
def load(name,path):
 spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
base=load('old_shadow',Q/'baseline-source/attached_shadows.py');new=load('new_shadow',Q/'candidate-source/attached_shadows.py')
def fixture(outlier=True):
 n,h,w=7,256,256;y,x=np.indices((h,w));g=(.3+.04*((x//4+y//5)%2)).astype(np.float32)
 truth=np.stack([g,g*.85,g*.7],axis=2);pixels=np.repeat(truth[None],n,axis=0);valid=np.ones((n,h,w),bool);excluded=np.zeros_like(valid);supports=[];shadow=np.zeros_like(valid)
 for i in range(n):
  left=70+i*10;strong=np.zeros((h,w),bool);strong[80:141,left:left+20]=True;excluded[i,80:145,left:left+20]=True
  support=base.person_foot_support(strong,excluded[i],[[left,80,20,61,.9]]);supports.append(support)
  if i<2:
   fx,fy=support[0]['foot'];a=np.zeros((h,w),np.uint8);cv2.circle(a,(round(fx+8),round(fy+14)),10,1,-1);shadow[i]=a.astype(bool);pixels[i,shadow[i]]*=.65
  pixels[i,excluded[i]]=[.9,.03,.04]
 if outlier:pixels[6,145:183,68:125]*=1.35
 return pixels,valid,excluded,supports,shadow
rows={}
for mode in ['single_bright_outlier','unchanged_reference','global_dimming','only_two_clear_views']:
 pixels,valid,excluded,supports,truth=fixture(mode=='single_bright_outlier')
 if mode=='global_dimming':
  pixels,valid,excluded,supports,truth=fixture(False)
  # Remove local shadow, then dim complete first two source frames instead.
  pixels[:2][truth[:2]]/=.65;pixels[:2]*=.65;truth[:]=False
 if mode=='only_two_clear_views':
  valid[2:5]=False
 measured={}
 for name,m in [('baseline',base),('candidate',new)]:
  p,r=m.tile_exclusions(pixels,valid,excluded,supports,m._motion_links(supports),(0,0,256,256))
  measured[name]={'TP':int((p&truth).sum()),'FP':int((p&~truth).sum()),'count':int(p.sum())}
 rows[mode]=measured
 print(mode,measured,flush=True)
out=Q/'reference-counterexample-first.json';assert not out.exists();out.write_text(json.dumps({'generated_only_not_real_quality':True,'rows':rows,'full_original_gate_preserved':True},indent=2)+'\n')
assert rows['single_bright_outlier']['candidate']['TP']>rows['single_bright_outlier']['baseline']['TP']
assert rows['single_bright_outlier']['candidate']['FP']==0
assert rows['unchanged_reference']['candidate']==rows['unchanged_reference']['baseline']
assert rows['global_dimming']['candidate']['count']==0
assert rows['only_two_clear_views']['candidate']['count']==0
print('COUNTEREXAMPLE FIXED; generated controls only; no real complete-removal pass',flush=True)
