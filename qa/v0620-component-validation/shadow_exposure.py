"""Estimate camera-wide channel exposure from common observed background.

Classification copies only; originals and eventual fused RGB remain untouched.
This cannot certify an individual pixel as shadow-free or handle moving-camera
parallax. Actual shadow classification retains the existing geometric gates.
"""
import numpy as np


def normalize_classification(pixels, valid, excluded):
    if pixels.dtype != np.float32 or pixels.ndim!=4 or pixels.shape[-1]!=3:
        raise ValueError('Linear float32 source stack required')
    if valid.dtype!=bool or excluded.dtype!=bool or valid.shape!=pixels.shape[:3] or excluded.shape!=valid.shape:
        raise ValueError('Matching visibility and exclusion arrays required')
    common=np.all(valid&~excluded,axis=0)
    median=np.median(pixels,axis=0)
    common &= np.all((median>.015)&(median<.8),axis=-1)
    if common.sum()<256:return pixels.copy(),{'supported':False,'common_pixels':int(common.sum())}
    gains=[]
    for source in pixels:
        ratios=source[common]/median[common]
        gain=np.median(ratios,axis=0)
        if not np.isfinite(gain).all() or (gain<.5).any() or (gain>2).any():
            return pixels.copy(),{'supported':False,'out_of_exposure_range':True}
        gains.append(gain)
    gains=np.asarray(gains,np.float32)
    adjusted=np.clip(pixels/gains[:,None,None,:],0,1).astype(np.float32)
    return adjusted,{'supported':True,'common_pixels':int(common.sum()),'channel_gains':gains.tolist(),
                     'only_classifier_RGB_normalized':True,'sample_values_not_modified':True}
