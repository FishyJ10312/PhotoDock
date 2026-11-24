"""Native appearance and two-sided motion refinement of an existing selection.

This only proposes visible source masks for review. No RGB is generated or
filtered, no hidden silhouette is invented, and no evaluation labels are used.
"""
import cv2
import numpy as np


def refine(rgb, selection, neighbours=(), *, keep=None):
    if rgb.dtype != np.uint8 or rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError('RGB uint8 source required')
    h,w=rgb.shape[:2]
    if selection.dtype != bool or selection.shape != (h,w) or max(h,w)>4000:
        raise ValueError('Native matching bool selection required')
    if any(n.dtype != bool or n.shape != (h,w) for n in neighbours):
        raise ValueError('Matching source-coordinate motion witnesses required')
    if keep is not None and (keep.dtype != bool or keep.shape!=(h,w)):
        raise ValueError('Matching manual protection required')
    base=selection.copy();votes=sum((n.astype(np.uint8) for n in neighbours),np.zeros((h,w),np.uint8))
    witnessed=(votes>=2) if len(neighbours)==2 else np.zeros((h,w),bool)
    proposed=base|witnessed
    if keep is not None:proposed &= ~keep;base &= ~keep
    yy,xx=np.nonzero(proposed)
    if not len(xx):return base,{'empty':True,'review_required':True}
    x0,y0=max(0,int(xx.min())-12),max(0,int(yy.min())-12)
    x1,y1=min(w,int(xx.max())+13),min(h,int(yy.max())+13)
    source=np.ascontiguousarray(rgb[y0:y1,x0:x1]);s=base[y0:y1,x0:x1];p=proposed[y0:y1,x0:x1]
    labels=np.full(s.shape,cv2.GC_PR_BGD,np.uint8)
    labels[p]=cv2.GC_PR_FGD
    inside=cv2.distanceTransform(s.astype(np.uint8),cv2.DIST_L2,5)
    outside=cv2.distanceTransform((~p).astype(np.uint8),cv2.DIST_L2,5)
    labels[inside>=3.]=cv2.GC_FGD
    labels[outside>=6.]=cv2.GC_BGD
    # Deep unselected holes are actual background constraints, not fill areas.
    if keep is not None:labels[keep[y0:y1,x0:x1]]=cv2.GC_BGD
    if not np.any(labels==cv2.GC_FGD) or not np.any(labels==cv2.GC_BGD):
        return base,{'insufficient_seeds':True,'review_required':True}
    cv2.setRNGSeed(62001)
    bg=np.zeros((1,65),np.float64);fg=np.zeros((1,65),np.float64)
    cv2.grabCut(source,labels,None,bg,fg,2,cv2.GC_INIT_WITH_MASK)
    result=np.zeros_like(base);result[y0:y1,x0:x1]=(labels==cv2.GC_FGD)|(labels==cv2.GC_PR_FGD)
    if keep is not None:result &= ~keep
    return result,{'native_crop':[x0,y0,x1,y1],'native_pixels_processed':int(s.size),
                   'two_sided_motion_addition_pixels':int((witnessed&~base).sum()),
                   'added':int((result&~base).sum()),'removed':int((base&~result).sum()),
                   'iterations':2,'per_frame_colour_GMM_fit':True,'neural_training':False,
                   'RGB_unchanged':True,'review_required':True,'hidden_parts_inferred':False}
