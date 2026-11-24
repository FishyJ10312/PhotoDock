"""Original-pair camera, flow and texture evidence. No identity fallback."""
from pathlib import Path
import sys
import cv2,numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path.insert(0,str(W));sys.path.insert(0,str(W/'qa/v0621-thin-structures'))
from stacking import AlignmentReference
from camera_perspective import CameraPerspective
from native_temporal import fields
from background_evidence import GEOMETRY_PX,CYCLE_PX,exposure_stable

def observe(target,source,target_object,source_object,target_candidate):
    h,w=target.shape[:2]
    if target.shape!=source.shape or source.dtype!=np.uint8 or target.dtype!=np.uint8:raise ValueError('Same native frame shapes required')
    blocked=target_object|source_object
    cache=AlignmentReference(target);cache.mask=(~cv2.resize(blocked.astype(np.uint8),cache.size,interpolation=cv2.INTER_NEAREST).astype(bool)).astype(np.uint8)*255
    camera=CameraPerspective(cache);H,report=camera.estimate(source)
    backcache=AlignmentReference(source);backcache.mask=cache.mask.copy();backcamera=CameraPerspective(backcache);Hback,backreport=backcamera.estimate(target)
    if report['feature_residual_px']>GEOMETRY_PX or backreport['feature_residual_px']>GEOMETRY_PX:raise ValueError('Native camera feature residual exceeds existing .5px gate')
    a,b,forward,back=fields(source,target);lh,lw=a.shape;ly,lx=np.mgrid[:lh,:lw].astype(np.float32)
    smallx=lx+back[...,0];smally=ly+back[...,1]
    returned=cv2.remap(forward,smallx,smally,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    cycle=np.hypot((back[...,0]+returned[...,0])*w/lw,(back[...,1]+returned[...,1])*h/lh)
    # Native geometry and real reverse-flow cycle, not H inverse self-agreement.
    residual_cycle=cv2.resize(cycle,(w,h),interpolation=cv2.INTER_LINEAR)
    flow=cv2.resize(back,(w,h),interpolation=cv2.INTER_LINEAR);flow[...,0]*=w/lw;flow[...,1]*=h/lh
    y,x=np.mgrid[:h,:w].astype(np.float32);mx=x+flow[...,0];my=y+flow[...,1]
    inv=np.linalg.inv(H);den=inv[2,0]*x+inv[2,1]*y+inv[2,2]
    cx=np.ascontiguousarray((inv[0,0]*x+inv[0,1]*y+inv[0,2])/den,dtype=np.float32)
    cy=np.ascontiguousarray((inv[1,0]*x+inv[1,1]*y+inv[1,2])/den,dtype=np.float32)
    camera_den=Hback[2,0]*x+Hback[2,1]*y+Hback[2,2]
    rx=(Hback[0,0]*x+Hback[0,1]*y+Hback[0,2])/camera_den;ry=(Hback[1,0]*x+Hback[1,1]*y+Hback[1,2])/camera_den
    camera_cycle=np.hypot(rx-cx,ry-cy)
    residual=np.hypot(mx-cx,my-cy);bounded=(mx>=0)&(mx<w-1)&(my>=0)&(my<h-1)&(cx>=0)&(cx<w-1)&(cy>=0)&(cy<h-1)
    reliable=bounded&np.isfinite(residual)&(residual_cycle<=CYCLE_PX)&(camera_cycle<=CYCLE_PX)
    actual=cv2.remap(source,mx,my,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    flow_body=cv2.remap(source_object.astype(np.uint8),mx,my,cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT)>0
    color=np.max(np.abs(actual.astype(np.int16)-target.astype(np.int16)),axis=-1)<=28
    moving_foreground=reliable&(residual>GEOMETRY_PX)&flow_body&color
    rgb=cv2.remap(source,cx,cy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    object_camera=cv2.remap(source_object.astype(np.uint8),cx,cy,cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT)>0
    static=reliable&(residual<=GEOMETRY_PX)&~target_object&~object_camera
    exposure=exposure_stable(target,rgb,static&~target_candidate)
    return rgb,static,object_camera,moving_foreground,exposure,{
        'camera':report,'reverse_camera':backreport,'measured_static_native_pixels':int(static.sum()),
        'measured_moving_FG_pixels':int(moving_foreground.sum()),'native_flow_side':[lw,lh],
        'geometry_gate_px':GEOMETRY_PX,'actual_flow_cycle_gate_px':CYCLE_PX,'whole_pair_exposure_stable':exposure,
        'dense_flow_at_limited_resolution_is_not_native_patch_correspondence_certification':True,
        'review_evidence_only_not_clean_background_admission':True}
