"""Bounded, measured-gradient correction of background compositing seams.

No new geometry: only small color adjustments where a person was excluded and
at least one real background sample exists. Unobserved pixels remain untouched.
"""
from contextlib import ExitStack
import warnings
import cv2
import numpy as np

THRESHOLD=6.0
SCREEN=.005
MAX_CORRECTION=16.0
CORE=256
HALO=64


def codes(linear):
    v=np.clip(linear,0,1)
    return np.where(v<=.0031308,v*12.92,1.055*v**(1/2.4)-.055)*255


def _solve(rhs,domain):
    """Screened Poisson with zero correction outside the measured domain."""
    mask=domain[...,None];rhs=rhs*mask
    kernel=np.array([[0,1,0],[1,0,1],[0,1,0]],np.float32)
    def operator(value):
        return ((4+SCREEN)*value-cv2.filter2D(value,-1,kernel,borderType=cv2.BORDER_CONSTANT))*mask
    correction=np.zeros_like(rhs);residual=rhs.copy();direction=residual.copy()
    squared=float(np.sum(residual*residual));initial=squared
    if initial==0:return correction,0
    for iteration in range(180):
        projected=operator(direction);denominator=float(np.sum(direction*projected))
        if not np.isfinite(denominator) or denominator<=0:raise ValueError('背景接缝求解异常，请重新生成')
        step=squared/denominator;correction+=step*direction;residual-=step*projected
        updated=float(np.sum(residual*residual))
        if not np.isfinite(updated):raise ValueError('背景接缝求解无效，请重新生成')
        if updated<=max(initial*1e-8,1e-8):return correction,iteration+1
        direction=residual+(updated/squared)*direction;squared=updated
    return correction,180


def repair_seams(result,frames,exclusions,progress=None):
    from clean_background import _readers
    h,w,_=result.shape;n=len(frames)
    rhs=np.zeros_like(result);domain=np.zeros((h,w),bool);edge_count=0
    with ExitStack() as handles:
        images=_readers(handles,frames,result.shape,np.float16)
        masks=_readers(handles,exclusions,(h,w),np.bool_)
        starts=[f.tell() for f in images];mask_starts=[f.tell() for f in masks]
        # One lower halo row includes every vertical edge exactly once.
        for y in range(0,h,16):
            rows=min(16,h-y);read_rows=min(rows+1,h-y)
            tile=np.empty((n,read_rows,w,3),np.float32);deny=np.empty(tile.shape[:-1],bool)
            for i,(f,m) in enumerate(zip(images,masks)):
                f.seek(starts[i]+y*w*3*2);m.seek(mask_starts[i]+y*w)
                rgb=np.fromfile(f,dtype=np.float16,count=read_rows*w*3)
                excluded=np.fromfile(m,dtype=np.bool_,count=read_rows*w)
                if rgb.size!=read_rows*w*3 or excluded.size!=read_rows*w:raise ValueError('背景接缝缓存不完整')
                tile[i]=rgb.reshape(read_rows,w,3);deny[i]=excluded.reshape(read_rows,w)
            valid=np.isfinite(tile).all(-1);eligible=valid&~deny
            affected=(valid&deny).any(0)&eligible.any(0);domain[y:y+rows]=affected[:rows]
            if not affected.any():
                if progress:progress(.5*(y+rows)/h)
                continue
            source=codes(np.where(valid[...,None],tile,0));base=codes(result[y:y+read_rows])
            for axis in (1,2):
                left=[slice(None)]*4;right=left.copy()
                if axis==1:left[1]=slice(0,read_rows-1);right[1]=slice(1,read_rows)
                else:left[1]=right[1]=slice(0,rows);left[2]=slice(0,w-1);right[2]=slice(1,w)
                left,right=tuple(left),tuple(right);a,b=left[1:-1],right[1:-1]
                paired=eligible[left[:-1]]&eligible[right[:-1]]
                gradients=source[right]-source[left]
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore',RuntimeWarning)
                    target=np.nanmedian(np.where(paired[...,None],gradients,np.nan),axis=0)
                    deviation=np.nanmedian(np.where(paired[...,None],np.abs(gradients-target),np.nan),axis=0)
                difference=target-(base[b]-base[a])
                unsupported=np.max(np.abs(difference)/(THRESHOLD+2.5*deviation),axis=-1)>1
                use=unsupported&paired.any(0)&(affected[a]|affected[b])
                edge_count+=int(use.sum());difference=np.where(use[...,None],difference,0)
                rhs[y:y+read_rows][a]-=difference;rhs[y:y+read_rows][b]+=difference
            if progress:progress(.5*(y+rows)/h)
    rhs*=domain[...,None]
    changed=tiles=iterations=0;maximum=0.
    if edge_count:
        for y in range(0,h,CORE):
            for x in range(0,w,CORE):
                y1,x1=min(h,y+CORE),min(w,x+CORE)
                sy,sx=max(0,y-HALO),max(0,x-HALO);ey,ex=min(h,y1+HALO),min(w,x1+HALO)
                # Halo domain is mandatory even for a tile with no local edge.
                piece=rhs[sy:ey,sx:ex]
                if not np.any(piece):continue
                delta,count=_solve(piece,domain[sy:ey,sx:ex]);iterations=max(iterations,count);tiles+=1
                correction=np.clip(delta[y-sy:y1-sy,x-sx:x1-sx],-MAX_CORRECTION,MAX_CORRECTION)
                selected=domain[y:y1,x:x1]&np.any(correction!=0,axis=-1)
                block=result[y:y1,x:x1];adjusted=np.clip((codes(block)+correction)/255,0,1)
                adjusted=np.where(adjusted<=.04045,adjusted/12.92,((adjusted+.055)/1.055)**2.4)
                block[selected]=adjusted[selected]
                maximum=max(maximum,float(np.abs(correction).max()));changed+=int((np.max(np.abs(correction),axis=-1)>=.5).sum())
            if progress:progress(.5+.5*y1/h)
    elif progress:progress(1.)
    return {'method':'measured RGB gradients, screened Poisson color correction',
            'candidate_edges':edge_count,'pixels_adjusted_ge_half_code':changed,
            'maximum_adjustment_srgb_codes':round(maximum,4),'adjustment_limit_srgb_codes':MAX_CORRECTION,
            'tile_core':CORE,'tile_halo':HALO,'tiles_solved':tiles,'max_iterations':iterations,
            'unobserved_pixels_changed':False,'outside_person_regions_changed':False,
            'gradient_threshold_codes':THRESHOLD,'screen':SCREEN,'inpainting':False}
