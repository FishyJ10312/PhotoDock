"""Catch averaging a nonexistent flow, phase picking, scaling and invalid GT."""
from pathlib import Path
import json,numpy as np
from four_sample_evidence import gt_samples,errors
Q=Path(__file__).resolve().parent;rows=[]
g=np.zeros((2,2,2),np.float32);g[:,1,0]=10;s=gt_samples(g,(1,1));p=np.float32([[[5,0]]]);r=errors(p,s)
assert r['min_error'][0,0]==5 and np.linalg.norm(p-s.mean(2))==0;rows.append({'case':'averaged_foreground_background_motion_is_not_a_correspondence','incorrect_mean_error':0,'correct_min4_error':5})
p=np.float32([[[10,0]]]);r=errors(p,s);assert r['min_error'][0,0]==0 and r['max_error'][0,0]==10 and r['spread'][0,0]==10;rows.append({'case':'closest_phase_does_not_certify_unique_surface','benchmark_min':0,'all_phase_max':10})
g[:]=[4,2];s=gt_samples(g,(1,1));r=errors(np.float32([[[4,2]]]),s);assert r['min_error'][0,0]==0;rows.append({'case':'native_vectors_not_divided_by2','error':0})
g[:]=np.nan;r=errors(np.zeros((1,1,2),np.float32),gt_samples(g,(1,1)));assert not r['valid'].any() and np.isinf(r['min_error']).all();rows.append({'case':'all_invalid_is_unknown_not_perfect_error','valid':False})
p=Q/'four-sample-controls-first.json';assert not p.exists();p.write_text(json.dumps({'rows':rows,'generated_metric_contract_not_scene_quality':True},indent=2)+'\n');print(json.dumps(rows,indent=2))
