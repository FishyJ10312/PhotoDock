"""An explicitly selected static region, separate from global time integration.

Global pixels, masks, alignment and model inference remain untouched. Accepted
local samples are resampled once from decoded source RGB, with the same local
matrix for validity and exclusion. At least three non-excluded observations
are required per pixel; otherwise retain the original global composition.
"""
import cv2
import numpy as np


def sample_region(rgb, source_mask, matrix, bounds):
    h, w = rgb.shape[:2]
    x0, y0, x1, y1 = bounds
    height, width = y1-y0, x1-x0
    if source_mask.shape != (h,w) or source_mask.dtype != bool:
        raise ValueError('静态细节区的人像遮罩无效')
    matrix = np.asarray(matrix, np.float64)
    if matrix.shape != (2,3) or not np.isfinite(matrix).all():
        raise ValueError('静态细节区的对齐矩阵无效')
    # Decode one source channel at a time. Each channel is resampled once
    # directly from the real source; no intermediate globally warped image.
    # Keeping the full source coordinate system also avoids crop-origin
    # rounding differences in OpenCV's fixed-point interpolation.
    local=matrix.copy();local[:,2]-=[x0,y0]
    from imaging import _LINEAR_LUT, warp_exclusion_mask
    pixels=np.empty((height,width,3),np.float32)
    for channel in range(3):
        plane=_LINEAR_LUT[rgb[...,channel]]
        pixels[...,channel]=cv2.warpAffine(plane,local,(width,height),flags=cv2.INTER_LINEAR)
        del plane
    valid=cv2.warpAffine(np.ones((h,w),np.float32),local,(width,height),flags=cv2.INTER_LINEAR)>.999
    exclude=warp_exclusion_mask(source_mask,local,(height,width))
    return pixels,valid,exclude


class DetailRegion:
    def __init__(self, shape, bounds, feather, expected):
        self.bounds=tuple(bounds)
        x0,y0,x1,y1=self.bounds
        if not (0<=x0<x1<=shape[1] and 0<=y0<y1<=shape[0]):
            raise ValueError('静态细节区在当前图像中无效')
        self.shape=(y1-y0,x1-x0,3)
        self.acc=np.zeros(self.shape,np.float32)
        self.count=np.zeros(self.shape[:2],np.uint16)
        self.feather,self.expected,self.seen=feather,expected,0
        self.records=[]

    def add(self,index,pixels,valid,exclude,matrix=None,diagnostic=None):
        if index!=self.seen or index>=self.expected:
            raise ValueError('静态细节区采样顺序错误')
        if pixels is None:
            self.records.append({'frame':index,'accepted':False,'local_matrix':None,'alignment':diagnostic})
        else:
            if pixels.shape!=self.shape or valid.shape!=self.shape[:2] or exclude.shape!=valid.shape or valid.dtype!=bool or exclude.dtype!=bool:
                raise ValueError('静态细节区采样形状错误')
            if not np.isfinite(pixels[valid]).all():
                raise ValueError('静态细节区存在无效采样')
            keep=valid&~exclude
            for y in range(0,self.shape[0],128):
                end=min(y+128,self.shape[0])
                self.acc[y:end]+=np.where(keep[y:end,:,None],pixels[y:end],0)
            self.count+=keep.astype(np.uint16)
            self.records.append({'frame':index,'accepted':True,
                'local_matrix':None if matrix is None else np.asarray(matrix).tolist(),
                'valid_samples':int(valid.sum()),'excluded_samples':int((valid&exclude).sum()),
                'eligible_samples':int(keep.sum()),'alignment':diagnostic})
        self.seen+=1

    def finish(self,global_pixels):
        if self.seen!=self.expected:
            raise ValueError('静态细节区采样不完整')
        x0,y0,x1,y1=self.bounds
        radius=min(self.shape[:2])*self.feather
        xx=np.arange(x1-x0)[None,:]
        xdistance=np.minimum(xx,x1-x0-1-xx)
        adopted=0
        # Blend only inside the explicit region, only at independently counted
        # pixels. The caller's original composition is the fallback, not a
        # frozen main-frame replacement disguised as multi-frame detail.
        for y in range(0,self.shape[0],128):
            end=min(y+128,self.shape[0]);counts=self.count[y:end]
            eligible=counts>=3
            if radius<=0:
                alpha=eligible.astype(np.float32)
            else:
                yy=np.arange(y,end)[:,None]
                distance=np.minimum(xdistance,np.minimum(yy,self.shape[0]-1-yy))
                alpha=np.clip(distance/radius,0,1).astype(np.float32)
                alpha=alpha*alpha*(3-2*alpha)
                alpha*=eligible
            adopted+=int((alpha>0).sum())
            local=self.acc[y:end]/np.maximum(counts,1)[...,None]
            target=global_pixels[y0+y:y0+end,x0:x1]
            # Avoid even nominal writes to alpha==0 locations, including NaN
            # propagation from a discarded sample or floating-point roundoff.
            active=alpha>0
            weight=alpha[active,None]
            target[active]=local[active]*weight+target[active]*(1-weight)
        return {'method':'user-selected static-region local clear-sample linear mean',
            'bounds':list(self.bounds),'minimum_nonexcluded_observations':3,
            'accepted_frames':sum(r['accepted'] for r in self.records),
            'adopted_pixels':adopted,'region_pixels':int(self.count.size),
            'minimum_clear_samples':int(self.count.min()),'maximum_clear_samples':int(self.count.max()),
            'under_supported_pixels':int((self.count<3).sum()),
            'fallback':'original global composition where fewer than three valid unmasked samples exist',
            'outside_region':'original global composition bit-identical',
            'source_samples':'unmasked by current model, not independently certified clear or sharp',
            'records':self.records,'inpainting':False,'sharpening':False,
            'limitations':'Explicit static region only; local parallax disagreement, moving subjects, source blur and model misses may remain.'}

    def close(self):
        self.acc=self.count=None
