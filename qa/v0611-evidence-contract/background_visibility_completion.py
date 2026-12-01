"""Nonrecursive measured background witnesses inside coarse actor envelopes.

New witnesses require the same observed 3x3 RGB patch in three *original*
trusted views, two-dimensional texture and no selected/model foreground in
this source. RGB is used only for qualification and is never changed.
"""
import cv2
import numpy as np

def complete(rgb,original_visible,occupied):
    rgb=np.asarray(rgb);visible=np.asarray(original_visible,bool);occupied=np.asarray(occupied,bool)
    if rgb.dtype!=np.uint8 or rgb.shape!=visible.shape+(3,) or occupied.shape!=visible.shape:
        raise ValueError('matching native RGB and visibility evidence required')
    n,h,w=visible.shape;kernel=np.ones((3,3),np.uint8)
    trusted=np.stack([cv2.erode(v.astype(np.uint8),kernel,borderType=cv2.BORDER_CONSTANT,borderValue=0)>0 for v in visible])
    output=visible.copy();reports=[]
    for i in range(n):
        gray=cv2.cvtColor(rgb[i],cv2.COLOR_RGB2GRAY).astype(np.float32)
        gx=cv2.Sobel(gray,cv2.CV_32F,1,0,ksize=3,scale=1/8)
        gy=cv2.Sobel(gray,cv2.CV_32F,0,1,ksize=3,scale=1/8)
        xx=cv2.boxFilter(gx*gx,-1,(5,5));yy=cv2.boxFilter(gy*gy,-1,(5,5));xy=cv2.boxFilter(gx*gy,-1,(5,5))
        eigen=(xx+yy-np.sqrt((xx-yy)**2+4*xy*xy))*.5
        observable=eigen>=1.;votes=np.zeros((h,w),np.uint8)
        for j in range(n):
            if j==i:continue
            difference=np.max(np.abs(rgb[i].astype(np.int16)-rgb[j].astype(np.int16)),-1)
            patch=cv2.erode((difference<=3).astype(np.uint8),kernel,borderType=cv2.BORDER_CONSTANT,borderValue=0)>0
            votes+=trusted[j]&patch
        added=~visible[i]&~occupied[i]&observable&(votes>=3)
        output[i]|=added
        reports.append({'index':i,'new_measured_background_witnesses':int(added.sum()),
                        'reference_views_are_original_not_recursive_predictions':True})
    return output,reports
