"""Original negative controls and actual canonical source removals."""
from pathlib import Path
import json,sys
Q=Path(__file__).resolve().parent;W=Q.parents[1];O=W/'qa/v0608-region-cohorts';sys.path.insert(0,str(W))
import numpy as np
from PIL import Image
from alignment_geometry import warp_frame
from imaging import warp_exclusion_mask
from brush_mask import rasterize_frame
stage=sys.argv[1];records=[];leaf=[];pool=[];anchors=[];foreground=[];f=np.load(W/'qa/v0604-temporal-completion/shadow-fixtures/2560-1280.npz');lx,ly,_,_=f['box'];leaf_points=[(int(i),int(x+lx),int(y+ly)) for i,y,x in zip(*np.nonzero(f['old_extra']))];f.close()
for key in ('a','b'):
    meta=json.loads((W/'qa/v0607-cohort-continuity/cache'/key/'meta.json').read_text());ox,oy,r,b=meta['box'];before=np.load(O/'plans-coverage-pinned'/key/'eligible.npy',mmap_mode='r');after=np.load(Q/stage/key/'eligible.npy',mmap_mode='r');extra=np.load(Q/stage/key/'extra.npy',mmap_mode='r');assert np.array_equal(before&~after,extra);assert not (after&~before).any();params=json.loads((O/'composed-pinned'/key/'request.json').read_text());tid=params['remove_brush']['tracking']['id']
    for i,aid in enumerate(params['ids']):
        info=json.loads((W/'qa/v0607-cohort-continuity/model-inputs'/key/('%02d.json'%i)).read_text());h,w=info['shape'];matrix=meta['recipe']['transforms'][i];matrix=None if matrix is None else np.array(matrix,float)
        impulse=np.zeros((h,w),np.float32);marker_count=0
        for point,label in zip(info['points'],info['labels']):
            if label==0:
                x,y=info['crop'][0]+point[0],info['crop'][1]+point[1];impulse[y,x]=1;marker_count+=1
        positive=warp_frame(impulse,matrix,(w,h))>0 if matrix is not None else impulse>0;new=int((positive[oy:b,ox:r]&extra[i]).sum());anchors.append({'scene':key,'frame':i,'original_background_markers':marker_count,'newly_denied_positive_contributions':new})
        if key=='a':
            for frame,x,y in leaf_points:
                if frame==i:leaf.append({'frame':i,'world_xy':[x,y],'newly_denied':bool(extra[i,y-oy,x-ox])})
        elif i==21:
            for x,y in [(450,581),(450,582),(451,582),(450,583),(451,583)]:pool.append({'world_xy':[x,y],'newly_denied':bool(extra[i,y-oy,x-ox])})
        if key=='b' and i==23:
            native=np.array(Image.open(O/'composed-pinned'/key/'library/brush-tracks'/tid/(aid+'.mask.png')))>0;mask=rasterize_frame(params['remove_brush'],aid,(h,w),base=native)
            for point in json.loads((W/'qa/v0604-temporal-completion/source-points.json').read_text())['foreground']:
                x,y=point['xy'];impulse=np.zeros((h,w),np.float32);impulse[y,x]=1;positive=warp_frame(impulse,matrix,(w,h))>0;remaining=int((positive[oy:b,ox:r]&after[i]).sum());foreground.append({**point,'native_still_excluded':bool(mask[y,x]),'remaining_positive_contributions':remaining})
    records.append({'scene':key,'newly_denied_samples':int(extra.sum()),'minimum_remaining_real_sources':int(after.sum(0).min())})
result={'stage':stage,'scenes':records,'known_unselected_leaf':leaf,'unverified_pool_edge':pool,'all_original_background_markers':anchors,'frozen_foreground_points':foreground,'scope':'sparse source controls, not whole target or shadow truth'};(Q/(stage+'-source-audit.json')).write_text(json.dumps(result,indent=2)+'\n');summary={'leaf_new':sum(v['newly_denied'] for v in leaf),'pool_new':sum(v['newly_denied'] for v in pool),'original_background_marker_new':sum(v['newly_denied_positive_contributions'] for v in anchors),'foreground_remaining':sum(v['remaining_positive_contributions'] for v in foreground)};print(json.dumps(summary));assert not any(summary.values())
