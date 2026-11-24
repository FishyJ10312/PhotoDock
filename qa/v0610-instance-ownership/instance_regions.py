"""Whole residual proposals require selected-instance and background evidence."""
import cv2
import numpy as np

def whole_region_evidence(active,constraints,clear_views,*,ownership=None,seeds=None):
    active=np.asarray(active,bool);extra=np.zeros_like(active)
    _,labels,stats,_=cv2.connectedComponentsWithStats(active.astype(np.uint8),8)
    height,width=active.shape;reports=[]
    for label in range(1,len(stats)):
        x,y,w,h,area=(int(v) for v in stats[label]);box=(slice(y,y+h),slice(x,x+w));c=labels[box]==label
        owned=None if ownership is None else float(ownership[box][c].mean())
        seed_count=None if seeds is None else int((seeds[box]&c).sum())
        ids=[]
        if x==0 or y==0 or x+w==width or y+h==height:reason='whole_region_reaches_unknown_ROI_boundary'
        elif (constraints[box]&c).any():reason='original_background_or_manual_constraint'
        elif owned is not None and owned<.7:reason='not_the_selected_instance_across_frames'
        elif seed_count is not None and seed_count<3:reason='fewer_than_three_selected_instance_material_anchors'
        else:
            visible=clear_views[(slice(None),)+box][:,c]
            ids=np.flatnonzero(np.all(visible,axis=1)).tolist()
            reason='same_three_whole_clear_views' if len(ids)>=3 else 'three_whole_clear_views_unavailable'
        ok=reason=='same_three_whole_clear_views'
        if ok:extra[box]|=c
        reports.append({'box':[x,y,x+w,y+h],'pixels':area,'accepted':ok,'reason':reason,
                        'selected_instance_fraction':owned,'same_whole_clear_sources':ids})
        reports[-1]['whole_region_selected_instance_anchor_pixels']=seed_count
    return extra,reports
