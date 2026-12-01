"""Recompute the actual previous worst edge; never move full quality windows."""
from pathlib import Path
import json,sys
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path[:0]=[str(W),str(W/'qa/v0606-instance-surface')]
import numpy as np
from seam_repair import codes
old=W/'qa/v0610-instance-ownership'
reports=[]
for row in json.loads((old/'whole-instance-full-trajectory.json').read_text()):
    key=row['scene'];worst=row['results'][-1]['worst'];x,y=worst['world_xy'];axis=worst['axis']
    cache=W/'qa/v0607-cohort-continuity/cache'/key;meta=json.loads((cache/'meta.json').read_text());ox,oy,_,_=meta['box']
    p=np.load(cache/'pixels.npy',mmap_mode='r');e=np.load(old/'whole-instance-candidate'/key/'eligible.npy',mmap_mode='r')
    a=np.array(p[:,y-oy,x-ox]);b=np.array(p[:,y-oy+(axis==0),x-ox+(axis==1)])
    ea=np.array(e[:,y-oy,x-ox]);eb=np.array(e[:,y-oy+(axis==0),x-ox+(axis==1)]);common=ea&eb
    ma=codes(a[ea].sum(0)/np.float32(ea.sum()));mb=codes(b[eb].sum(0)/np.float32(eb.sum()));ca=codes(a[common].sum(0)/np.float32(common.sum()));cb=codes(b[common].sum(0)/np.float32(common.sum()))
    value=float(np.max(np.abs((mb-ma)-(cb-ca))));reports.append({'scene':key,'fixed_previous_worst_edge':worst,'actual_original_photon_step_codes':value,'original_two_code_bound_pass':value<=2,'does_not_replace_full_ROI_scan':True})
(Q/'baseline-edge-repro.json').write_text(json.dumps(reports,indent=2)+'\n');print(json.dumps(reports,indent=2))
assert all(v['original_two_code_bound_pass'] for v in reports),'Original whole-removal quality remains red'
