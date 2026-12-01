"""Deterministic part hypotheses from exactly the user's initial union mask.

Erosion identifies cores only. Every original selected pixel is restored by
partition, and original holes/background are never filled. IDs are geometric
proposals, not semantic person/leg/wheel labels.
"""
import cv2
import numpy as np


def split_selection(seed, max_parts=4):
    if not isinstance(seed,np.ndarray) or seed.dtype!=bool or seed.ndim!=2:
        raise ValueError('A native boolean first selection is required')
    if max_parts<1 or max_parts>4 or max(seed.shape)>4000:
        raise ValueError('At most four parts on the existing editing grid')
    area=int(seed.sum())
    if not area:return [],{'empty':True,'input_pixels':0}
    distance=cv2.distanceTransform(seed.astype(np.uint8),cv2.DIST_L2,5)
    core_threshold=max(3.,min(12.,float(distance.max())*.15))
    cores=(distance>=core_threshold).astype(np.uint8)
    _,labels,stats,_=cv2.connectedComponentsWithStats(cores,8)
    allowed=[i for i in range(1,len(stats)) if stats[i,cv2.CC_STAT_AREA]>=max(64,area*.01)]
    allowed=sorted(allowed,key=lambda i:(-int(stats[i,cv2.CC_STAT_AREA]),i))[:max_parts]
    if len(allowed)<2:
        return [seed.copy()],{'input_pixels':area,'parts':1,'no_new_partition_information':True,
                             'threshold':core_threshold,'seed_union_exact':True}
    selected=np.isin(labels,allowed)
    _,nearest=cv2.distanceTransformWithLabels((~selected).astype(np.uint8),cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_CCOMP)
    parts=[]
    for key in allowed:
        ids=np.unique(nearest[labels==key]);assert len(ids)==1 and ids[0]>0
        parts.append(seed&(nearest==ids[0]))
    coverage=np.stack(parts).sum(0)
    assert np.array_equal(coverage,seed.astype(np.int64)), 'Parts must neither lose nor add seed pixels'
    return parts,{'input_pixels':area,'parts':len(parts),'threshold':core_threshold,
                  'core_areas':[int(stats[i,cv2.CC_STAT_AREA]) for i in allowed],
                  'part_areas':[int(p.sum()) for p in parts],'seed_union_exact':True,
                  'semantic_part_labels':False,'new_or_hidden_pixels_inferred':False}
