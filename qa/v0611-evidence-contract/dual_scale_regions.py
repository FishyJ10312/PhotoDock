"""Experimental whole-instance observation, distinct from RGB flow ownership.

Two scales use the same model and are correlated, not independent truth.
Both must agree on the *whole connected* proposed region. Original background
constraints and three common clear donor views remain hard vetoes. The result
is a review-only source eligibility proposal, never an RGB replacement.
"""
import cv2
import numpy as np

def qualify(first,second,cores,constraints,clear_views,valid):
    consensus=np.asarray(first,bool)&np.asarray(second,bool)&np.asarray(valid,bool)
    _,labels,stats,_=cv2.connectedComponentsWithStats(consensus.astype(np.uint8),8)
    kept=np.zeros_like(consensus);records=[];h,w=consensus.shape
    for label in range(1,len(stats)):
        x,y,bw,bh,area=(int(v) for v in stats[label]);box=(slice(y,y+bh),slice(x,x+bw));region=labels[box]==label
        anchors=int((cores[box]&region).sum());ids=[]
        if x==0 or y==0 or x+bw==w or y+bh==h:reason='unknown_trajectory_boundary'
        elif (constraints[box]&region).any():reason='original_background_or_manual_constraint'
        elif anchors<3:reason='no_selected_instance_core'
        else:
            ids=np.flatnonzero(np.all(clear_views[(slice(None),)+box][:,region],axis=1)).tolist()
            reason='whole_dual_scale_observation_with_three_clear_views' if len(ids)>=3 else 'whole_common_clear_views_missing'
        accepted=reason=='whole_dual_scale_observation_with_three_clear_views'
        if accepted:kept[box]|=region
        records.append({'box':[x,y,x+bw,y+bh],'pixels':area,'selected_core_anchors':anchors,
                        'clear_source_ids':ids,'reason':reason,'accepted':accepted})
    return kept,records
