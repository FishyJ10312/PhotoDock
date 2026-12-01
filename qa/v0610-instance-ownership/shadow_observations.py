"""Background eligibility and visible ground measurements are different roles."""
import warnings
import numpy as np

def observed_illumination(pixels,background_visible,opaque_core):
    pixels=np.asarray(pixels,np.float32);visible=np.asarray(background_visible,bool)
    opaque=np.asarray(opaque_core,bool)
    if pixels.shape[:3]!=visible.shape or opaque.shape!=visible.shape:raise ValueError('same-coordinate observations required')
    count=visible.sum(0,dtype=np.int16)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',RuntimeWarning)
        background=np.nanmedian(np.where(visible[...,None],pixels,np.nan),axis=0)
    background=np.nan_to_num(background);energy=np.sum(background*background,-1)
    gains=np.sum(pixels*background,-1)/np.maximum(energy,1e-6)
    attenuation=np.clip(1-gains,0,1)
    valid=(~opaque)&(count>=3)&(energy>.001)
    return attenuation.astype(np.float32),valid,background
