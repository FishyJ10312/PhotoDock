"""Infer occluding-instance motion from observed surrounding material anchors.

Affines classify whole uncertain boundaries only; original image geometry stays
unchanged. Independent spatial holdouts and reverse observations are mandatory.
"""
import cv2,numpy as np

def fit_observed_affine(points,destinations):
    p=np.asarray(points,float);q=np.asarray(destinations,float)
    if len(p)<12:return None,{'reason':'twelve_instance_anchors_unavailable'}
    centre=p.mean(0);scale=max(float(np.ptp(p,axis=0).max()),1.)
    design=np.c_[(p-centre)/scale,np.ones(len(p))]
    folds=((p[:,0].astype(int)//4+p[:,1].astype(int)//4)%2).astype(bool);errors=[]
    for fold in (False,True):
        train=folds==fold;check=~train
        if train.sum()<6 or check.sum()<6 or np.linalg.matrix_rank(design[train])<3:return None,{'reason':'independent_spatial_anchor_blocks_unavailable'}
        coeff=np.linalg.lstsq(design[train],q[train],rcond=None)[0]
        error=float(np.linalg.norm(design[check]@coeff-q[check],axis=-1).max());errors.append(error)
    if max(errors)>1.5:return None,{'reason':'instance_anchor_holdout_error','errors_px':errors}
    coeff=np.linalg.lstsq(design,q,rcond=None)[0];matrix=coeff[:2].T/scale
    matrix=np.c_[matrix,coeff[2]-centre@matrix.T]
    return matrix,{'reason':'independently_validated_instance_motion','heldout_max_errors_px':errors,'anchor_count':len(p)}

def sample(image,points):
    points=np.asarray(points,np.float32)
    return cv2.remap(np.asarray(image,np.float32),points[:,0][None],points[:,1][None],cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)[0]

def transform(points,matrix):return np.c_[points,np.ones(len(points))]@matrix.T

def verify_region(current,following,component_xy,anchor_xy,forward,backward,next_core,next_semantics):
    xy=np.asarray(anchor_xy,np.float32);c=np.asarray(component_xy,np.float32)
    if len(xy)<12:return False,{'reason':'twelve_instance_anchors_unavailable'}
    target=xy+sample(forward,xy);returned=target+sample(backward,target)
    h,w=current.shape[:2]
    valid=(target[:,0]>=0)&(target[:,1]>=0)&(target[:,0]<=w-1)&(target[:,1]<=h-1)
    valid &= np.linalg.norm(returned-xy,axis=-1)<=1.5
    valid &= np.max(np.abs(sample(current,xy)-sample(following,target)),axis=-1)<=28
    valid &= sample(next_core,target)>.999
    xy=xy[valid];target=target[valid];returned=returned[valid]
    model,proof=fit_observed_affine(xy,target)
    if model is None:return False,proof
    reverse,reverse_proof=fit_observed_affine(target,returned)
    if reverse is None:return False,{'reason':'reverse_instance_motion_unknown','reverse':reverse_proof}
    predicted=transform(c,model);cycled=transform(predicted,reverse)
    if (np.linalg.norm(cycled-c,axis=-1)>1.5).any():return False,{'reason':'whole_boundary_model_roundtrip_unknown'}
    inside=(predicted[:,0]>=0)&(predicted[:,1]>=0)&(predicted[:,0]<=w-1)&(predicted[:,1]<=h-1)
    source=sample(current,c);moved=sample(following,predicted);static=sample(following,c)
    moving_error=np.max(np.abs(source-moved),-1);static_error=np.max(np.abs(source-static),-1)
    associated=sample(next_semantics,predicted)>.999
    good=inside&associated&(moving_error<=28)&(np.linalg.norm(predicted-c,axis=-1)>=.75)
    fraction=float(good.mean());better=float(np.median(static_error)-np.median(moving_error))
    ok=fraction>=.7 and better>=3
    return ok,{'reason':'whole_boundary_matches_selected_instance_motion' if ok else 'whole_boundary_material_match_unknown',
               'whole_matching_fraction':fraction,'median_improvement_over_stationary_RGB_codes':better,
               'forward':proof,'reverse':reverse_proof,'RGB_or_background_geometry_changed':False}
