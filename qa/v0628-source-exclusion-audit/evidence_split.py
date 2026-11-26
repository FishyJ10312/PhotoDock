"""QA0628 add-on: split false-positive evidence into RGB-only and RGB+geometry.

The first audit required the QA0626 mesh conditional geometry gate for evidence; QA0626 qualified 0 layers
overall, so that requirement is almost never met and cannot discriminate. Here the RGB criterion is reported
on its own (camera homography geometry, unchanged), next to the original combined count. Diagnosis only.
"""
from pathlib import Path
import json,resource,sys,time
import numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1];OLD=W/'qa/v0626-visible-background-layers'
sys.path[:0]=[str(W/'qa/v0613-shared-surfaces')]
from conditional_sampler import codes
clock=time.monotonic();audit=json.loads((Q/'exclusion-audit.json').read_text());REASONS=audit['reasons'];BIT={r:1<<k for k,r in enumerate(REASONS)}
out={'scenes':{}}
for scene in 'ab':
 z=np.load(Q/scene/'gap-exclusion-bits.npz');gy,gx,bits,eligible,geom=z['gy'],z['gx'],z['bits'],z['eligible'],z['geometry'];G=len(gy)
 cached=np.load(W/'qa/v0607-cohort-continuity/cache'/scene/'pixels.npy',mmap_mode='r')
 rgb=np.stack([np.asarray(cached[i])[gy,gx] for i in range(24)]);finite=np.isfinite(rgb).all(-1);c=codes(np.nan_to_num(rgb))
 n_el=eligible.sum(0);rgb_fp=np.zeros((24,G),bool);disagree=np.zeros((24,G),bool)
 for i in range(24):
  ag=(np.abs(c[i][None]-c).max(-1)<=2)&finite[i][None]&finite;ag[i]=False
  rgb_fp[i]=(~eligible[i])&finite[i]&np.all(~eligible|ag,0)&(ag.sum(0)>=3)
  disagree[i]=(~eligible[i])&finite[i]&np.any(eligible&~ag,0)
 rows={}
 for r in REASONS:
  sole=bits==BIT[r]
  rows[r]={'sole_pairs':int(sole.sum()),'sole_pairs_rgb_only_false_positive_evidence':int((sole&rgb_fp).sum()),
   'sole_pairs_rgb_and_geometry_evidence':int((sole&rgb_fp&geom).sum()),'sole_pairs_disagree_with_an_eligible_frame':int((sole&disagree).sum()),
   'sole_pairs_neither':int((sole&~rgb_fp&~disagree).sum()),
   'gap_pixels_reaching3_rgb_only_evidence':int(((n_el+(sole&rgb_fp).sum(0))>=3).sum()),
   'gap_pixels_reaching3_rgb_and_geometry':int(((n_el+(sole&rgb_fp&geom).sum(0))>=3).sum())}
 any_frame=bits!=0
 rows['all_excluded_any_reason']={'pairs':int(any_frame.sum()),'rgb_only_false_positive_evidence':int((any_frame&rgb_fp).sum()),
  'gap_pixels_reaching3_rgb_only_any_reason':int(((n_el+(any_frame&rgb_fp).sum(0))>=3).sum())}
 np.savez_compressed(Q/scene/'rgb-evidence.npz',rgb_false_positive_evidence=rgb_fp,disagree_with_eligible=disagree)
 out['scenes'][scene]={'gap_pixels':G,'per_reason':rows,'geometry_check_pass_rate_on_excluded_pairs':float(geom[bits!=0].mean())}
 print(scene,json.dumps(out['scenes'][scene]),flush=True)
p=Q/'evidence-split.json';assert not p.exists()
p.write_text(json.dumps({**out,'diagnosis_only':True,'seconds':time.monotonic()-clock,'peak_RSS_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576},indent=2)+'\n')
