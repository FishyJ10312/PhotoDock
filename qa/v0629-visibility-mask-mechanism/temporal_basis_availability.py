"""QA0629 step 1c (before pre-registration): availability of the temporal basis only. No RGB, edges or seams.

For each gap pixel p, the occluder pass interval is [first,last] over frames whose QA0628 reason bits include
'person' (native foreground footprint) or 'instance' (QA0610 whole-instance prior). A visibility-only excluded
frame i is 'outside the pass' if i < first or i > last (or p is never covered). This uses masks only.
"""
from pathlib import Path
import json
import numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1];A28=W/'qa/v0628-source-exclusion-audit'
BIT={'person':2,'visibility':4,'instance':8};out={}
for key in 'ab':
 z=np.load(A28/key/'gap-exclusion-bits.npz');bits=z['bits'];G=bits.shape[1]
 occ=(bits&(BIT['person']|BIT['instance']))!=0;frames=np.arange(24)[:,None]
 any_occ=occ.any(0);first=np.where(any_occ,np.argmax(occ,0),24);last=np.where(any_occ,23-np.argmax(occ[::-1],0),-1)
 outside=(frames<first)|(frames>last)
 sole=bits==BIT['visibility']
 out[key]={'gap_pixels':int(G),'pixels_never_covered_by_occluder':int((~any_occ).sum()),
  'visibility_only_pairs':int(sole.sum()),'visibility_only_pairs_outside_pass':int((sole&outside).sum()),
  'visibility_only_pairs_inside_pass':int((sole&~outside).sum()),
  'pixels_with_any_outside_pass_visibility_only_frame':int((sole&outside).any(0).sum())}
 print(key,json.dumps(out[key]))
p=Q/'temporal-basis-availability.json';assert not p.exists();p.write_text(json.dumps(out,indent=2)+'\n')
