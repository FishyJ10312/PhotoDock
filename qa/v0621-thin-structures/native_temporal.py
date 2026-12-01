"""Native FG/BG/unknown transport around an existing semantic proposal.

The first complete selection is the only supplied native label. Small model
inputs never replace its fine labels. Newly observed semantic interiors can
seed the next step, but model boundary holes remain unknown until measured.
This produces a review proposal, not certified clean-background sample truth.
"""
import cv2
import numpy as np

FLOW_SIDE=1600
CYCLE_NATIVE=.5
BRIGHTNESS_CODES=28
BOUNDARY_SIDE=12.


def fields(previous,current):
    h,w=previous.shape[:2];scale=min(1.,FLOW_SIDE/max(h,w))
    a=cv2.cvtColor(previous,cv2.COLOR_RGB2GRAY);b=cv2.cvtColor(current,cv2.COLOR_RGB2GRAY)
    if scale<1:
        size=(round(w*scale),round(h*scale));a=cv2.resize(a,size,interpolation=cv2.INTER_AREA);b=cv2.resize(b,size,interpolation=cv2.INTER_AREA)
    engine=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    f=engine.calc(np.ascontiguousarray(a),np.ascontiguousarray(b),None)
    back=engine.calc(np.ascontiguousarray(b),np.ascontiguousarray(a),None)
    return a,b,f,back


def warp_state(previous,current,state,observations=None):
    if previous.dtype!=np.uint8 or current.dtype!=np.uint8 or previous.shape!=current.shape or previous.ndim!=3:
        raise ValueError('Matching native RGB uint8 frames required')
    h,w=state.shape
    if state.dtype!=np.uint8 or state.shape!=previous.shape[:2] or not np.isin(state,[0,1,2,3,4]).all():
        raise ValueError('Native unknown/background/foreground state required')
    a,b,forward,back=fields(previous,current) if observations is None else observations
    lh,lw=a.shape;yy,xx=np.mgrid[:lh,:lw].astype(np.float32)
    sx=xx+back[...,0];sy=yy+back[...,1]
    returned=cv2.remap(forward,sx,sy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    error=np.hypot((back[...,0]+returned[...,0])*w/lw,(back[...,1]+returned[...,1])*h/lh)
    photometric=cv2.remap(a,sx,sy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    reliable=(sx>=0)&(sx<=lw-1)&(sy>=0)&(sy<=lh-1)&np.isfinite(error)&(error<=CYCLE_NATIVE)&(np.abs(photometric.astype(np.int16)-b.astype(np.int16))<=BRIGHTNESS_CODES)
    result=np.zeros((h,w),np.uint8);xs=np.arange(w,dtype=np.float32)[None,:]
    for top in range(0,h,128):
        bottom=min(h,top+128);gx=np.broadcast_to((xs+.5)*lw/w-.5,(bottom-top,w)).copy()
        ys=np.arange(top,bottom,dtype=np.float32)[:,None];gy=np.broadcast_to((ys+.5)*lh/h-.5,(bottom-top,w)).copy()
        flow=cv2.remap(back,gx,gy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
        ok=cv2.remap(reliable.astype('uint8'),gx,gy,cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT)>0
        mx=xs+flow[...,0]*w/lw;my=ys+flow[...,1]*h/lh
        measured_rgb=cv2.remap(previous,mx,my,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
        # Equal luma is not source colour identity, particularly on thin rods.
        colour=np.max(np.abs(measured_rgb.astype(np.int16)-current[top:bottom].astype(np.int16)),axis=-1)<=BRIGHTNESS_CODES
        ok &= colour
        sample=cv2.remap(state,mx,my,cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT)
        result[top:bottom]=np.where(ok,sample,0)
    return result,{'known_native_pixels':int((result>0).sum()),'native_cycle_limit':CYCLE_NATIVE,'flow_wh':[lw,lh],
                   'native_RGB_identity_checked':True,'RGB_codes_limit':BRIGHTNESS_CODES}


def reseed(observed,semantic):
    result=observed.copy()
    inside=cv2.distanceTransform(semantic.astype('uint8'),cv2.DIST_L2,5)
    outside=cv2.distanceTransform((~semantic).astype('uint8'),cv2.DIST_L2,5)
    result[(result==0)&(inside>=4)]=3
    result[(result==0)&(outside>=BOUNDARY_SIDE)]=4
    return result


def reverse_observation(semantic):
    """A separately observed endpoint, never the propagated forward state.

    The semantic mask remains a prediction, not independent ground truth.
    """
    if semantic.dtype!=bool or semantic.ndim!=2:raise ValueError('Native endpoint proposal required')
    return np.where(semantic,3,4).astype(np.uint8)


def fuse(semantic,forward,reverse,keep=None):
    if semantic.dtype!=bool or forward.shape!=semantic.shape or reverse.shape!=semantic.shape:
        raise ValueError('Matching native proposal/state arrays required')
    inside=cv2.distanceTransform(semantic.astype('uint8'),cv2.DIST_L2,5)
    outside=cv2.distanceTransform((~semantic).astype('uint8'),cv2.DIST_L2,5)
    add=(forward==2)&np.isin(reverse,[2,3])&~semantic&(outside<=BOUNDARY_SIDE)
    remove=(forward==1)&np.isin(reverse,[1,4])&semantic&(inside<=BOUNDARY_SIDE)
    result=(semantic|add)&~remove
    if keep is not None:
        if keep.dtype!=bool or keep.shape!=semantic.shape:raise ValueError('Matching manual background protection required')
        result &= ~keep
    return result,{'added_measured_native_FG':int(add.sum()),'removed_measured_native_BG':int(remove.sum()),
                   'review_required':True,'model_interiors_are_not_clean_background_truth':True,'RGB_unchanged':True,
                   'first_native_label_required_for_changes':True}
