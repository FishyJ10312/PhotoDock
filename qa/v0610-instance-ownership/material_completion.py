"""Classify complete material boundaries; never render estimated alpha/RGB."""
import numpy as np

def observed_materials(linear_rgb,rgb8,mask,limit=64):
    positions=np.flatnonzero(np.asarray(mask).ravel())
    if not len(positions):return np.empty((0,3),np.float32)
    values=np.asarray(rgb8).reshape(-1,3)[positions]
    codes=(values[:,0]//16).astype(np.int32)*256+(values[:,1]//16).astype(np.int32)*16+values[:,2]//16
    bins,first,count=np.unique(codes,return_index=True,return_counts=True)
    chosen=first[np.argsort(-count,kind='stable')[:limit]]
    # Actual rare extrema remain measured samples, never averaged palette RGB.
    chosen=np.unique(np.r_[chosen,values.argmin(0),values.argmax(0)])
    return np.asarray(linear_rgb).reshape(-1,3)[positions[chosen]].copy()

def whole_material_support(current,background,materials):
    current=np.asarray(current,np.float32);background=np.asarray(background,np.float32)
    materials=np.asarray(materials,np.float32)
    if current.shape!=background.shape or current.shape[-1]!=3:raise ValueError('same measured RGB positions required')
    accepted=np.zeros(current.shape[:-1],bool);best=np.full(accepted.shape,np.inf,np.float32)
    for foreground in materials:
        direction=foreground-background;energy=np.sum(direction*direction,-1)
        alpha=np.sum((current-background)*direction,-1)/np.maximum(energy,1e-8)
        predicted=background+alpha[...,None]*direction
        relative=np.sqrt(np.sum((current-predicted)**2,-1)/np.maximum(np.sum(background*background,-1),.001))
        valid=(energy>=.0025)&(alpha>=.05)&(alpha<=1.05)&(relative<=.06)
        accepted|=valid;best=np.minimum(best,np.where(valid,relative,np.inf))
    return bool(accepted.all()) and accepted.size>0,{
        'entire_component_supported':bool(accepted.all()) and accepted.size>0,
        'pixels':int(accepted.size),'unsupported_pixels':int((~accepted).sum()),
        'actual_foreground_materials':len(materials),'same_original_mixture_bounds':True,
        'output_RGB_or_alpha_synthesised':False}
