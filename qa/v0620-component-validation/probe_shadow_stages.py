"""Targeted dev-stage instrumentation; never used to generate a prediction."""
from pathlib import Path
import sys,json,importlib.util
import numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(W))
import baseline_components as harness
spec=importlib.util.spec_from_file_location('probe_module',Q/'baseline-source/attached_shadows.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
root=W/'qa/v0619-public-data-feasibility/sample/development'
truth=np.stack([np.asarray(Image.open(root/'groundtruth'/f'{i:02d}.png').convert('L')) for i in range(6)])
rgb=np.stack([np.asarray(Image.open(root/'input'/f'{i:02d}.jpg').convert('RGB')) for i in range(6)]).astype('float32')/255
pixels=np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4);excluded=(truth==255)|(truth==170);valid=np.ones_like(excluded)
base=json.loads((Q/'baseline/first-result.json').read_text())['CDNet'];supports=base['supports'];links={tuple(x[:2]):tuple(x[2:]) for x in base['links']}
observations=[]
def trace(frame,event,arg):
 if event=='return' and frame.f_code.co_name=='tile_exclusions':
  v=frame.f_locals;x0,y0,x1,y1=v['tile'];gt=truth[:,y0:y1,x0:x1]==50
  observations.append({'tile':v['tile'],'shadow_samples_in_tile':int(gt.sum()),
   'shadow_samples_at_stage':{k:int((gt&v[k]).sum()) for k in ['eligible','dark_supported','chroma','texture','candidate','result']},
   'shadow_with_three_official_static_views':int((gt&((truth[:,y0:y1,x0:x1]==0).sum(0)>=3)).sum()),
   'component_keys':list(map(list,v['components']))})
 return trace
sys.settrace(trace)
for tile in base['tiles']:
 x0,y0,x1,y1=tile;m.tile_exclusions(pixels[:,y0:y1,x0:x1],valid[:,y0:y1,x0:x1],excluded[:,y0:y1,x0:x1],supports,links,tile)
sys.settrace(None)
out=Q/'shadow-development-stage-probe.json';assert not out.exists();out.write_text(json.dumps({'only_dev_labels_used_after_frozen_predictions':True,'observations':observations,'supports':supports,'links':base['links'],'three_static_upper_bound_for_all_labeled_shadow_samples':int(((truth==50)&((truth==0).sum(0)>=3)).sum())},indent=2)+'\n')
print(json.dumps(observations),flush=True)
