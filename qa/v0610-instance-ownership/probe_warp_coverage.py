"""Test interpolation-leak hypothesis without changing original brush masks."""
from pathlib import Path
import json,sys
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(W))
import numpy as np
from PIL import Image
from brush_mask import rasterize_frame
from imaging import warp_exclusion_mask
from alignment_geometry import warp_frame
results=[]
for key,index,point in [('a',8,[2587,1010]),('b',20,[501,574])]:
    old=W/'qa/v0608-region-cohorts/composed-pinned'/key
    meta=json.loads((W/'qa/v0607-cohort-continuity/cache'/key/'meta.json').read_text())
    params=json.loads((old/'request.json').read_text());tid=params['remove_brush']['tracking']['id'];aid=params['ids'][index]
    native=np.array(Image.open(old/'library/brush-tracks'/tid/(aid+'.mask.png')))>0
    effective=rasterize_frame(params['remove_brush'],aid,native.shape,base=native)
    matrix=meta['recipe']['transforms'][index];matrix=None if matrix is None else np.asarray(matrix,float)
    x,y=point;h,w=native.shape;weight=warp_frame(effective.astype(np.float32),matrix,(w,h)) if matrix is not None else effective.astype(np.float32)
    mask=warp_exclusion_mask(effective,matrix,native.shape)
    results.append({'scene':key,'source_index':index,'world_xy':point,
        'positive_native_foreground_interpolation_weight':float(weight[y,x]),
        'canonical_foreground_excluded':bool(mask[y,x]),
        'native_mask_missing_foreground_not_thresholded_away':bool(weight[y,x]==0 and not mask[y,x])})
(Q/'warp-coverage-probe.json').write_text(json.dumps(results,indent=2)+'\n');print(json.dumps(results,indent=2))
