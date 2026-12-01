"""Keep Spring's four native GT labels; precision is not physical accuracy."""
import numpy as np
def gt_samples(flow,rgb_shape):
    h,w=rgb_shape
    if flow.shape!=(h*2,w*2,2):raise ValueError('Four GT samples per native RGB pixel required')
    return flow.reshape(h,2,w,2,2).transpose(0,2,1,3,4).reshape(h,w,4,2).astype(np.float32)
def errors(prediction,samples):
    if prediction.shape!=samples.shape[:2]+(2,) or samples.shape[-2:]!=(4,2):raise ValueError('Native vectors and preserved four-phase labels required')
    valid=np.isfinite(samples).all(-1);delta=np.linalg.norm(prediction[:,:,None,:]-samples,axis=-1)
    minimum=np.where(valid,delta,np.inf).min(-1);maximum=np.where(valid,delta,-np.inf).max(-1);any_valid=valid.any(-1)
    spread=np.zeros(samples.shape[:2],np.float32)
    for a in range(4):
        for b in range(a):spread=np.maximum(spread,np.where(valid[...,a]&valid[...,b],np.linalg.norm(samples[...,a,:]-samples[...,b,:],axis=-1),0))
    return {'min_error':minimum,'max_error':maximum,'valid':any_valid,'valid_phase_count':valid.sum(-1),'spread':spread,'phase_errors':np.where(valid,delta,np.nan)}
