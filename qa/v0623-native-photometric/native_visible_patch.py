"""Mask-aware native correspondence with an independent centre observation.

Gain/offset are nuisance measurement parameters. No RGB image is corrected,
blurred or generated, and all queries retain an explicit failure status.
"""
import cv2,numpy as np

SIDE=15
RADIUS=7
MIN_FRACTION=.65

def sample(image,points,offsets):
    p=points[:,None,:]+offsets[None,:,:]
    # Exact bilinear observation: table-quantized remap phases cannot converge
    # to the existing native .0002px stopping condition.
    h,w=image.shape;x=p[...,0];y=p[...,1];ok=(x>=0)&(x<=w-1)&(y>=0)&(y<=h-1)
    xx=np.clip(x,0,w-1-1e-9);yy=np.clip(y,0,h-1-1e-9);ix=np.floor(xx).astype(int);iy=np.floor(yy).astype(int)
    fx=xx-ix;fy=yy-iy
    value=(1-fy)*((1-fx)*image[iy,ix]+fx*image[iy,ix+1])+fy*((1-fx)*image[iy+1,ix]+fx*image[iy+1,ix+1])
    return np.where(ok,value,0)

def bounded(points,shape):
    h,w=shape
    return np.isfinite(points).all(1)&(points[:,0]>=RADIUS+1)&(points[:,0]<=w-RADIUS-2)&(points[:,1]>=RADIUS+1)&(points[:,1]<=h-RADIUS-2)

def measure(reference,target,points,initial,reference_visible,target_visible):
    if reference.dtype!=np.uint8 or target.dtype!=np.uint8 or reference.ndim!=2 or reference.shape!=target.shape:
        raise ValueError('Matching native uint8 gray frames required')
    if reference_visible.dtype!=bool or target_visible.dtype!=bool or reference_visible.shape!=reference.shape or target_visible.shape!=target.shape:
        raise ValueError('Matching explicit visibility masks required')
    points=np.asarray(points,np.float64);initial=np.asarray(initial,np.float64)
    if points.shape!=initial.shape or points.ndim!=2 or points.shape[1]!=2:raise ValueError('Paired immutable query identities required')
    yy,xx=np.mgrid[-RADIUS:RADIUS+1,-RADIUS:RADIUS+1];offsets=np.column_stack([xx.ravel(),yy.ravel()]).astype(np.float32)
    heldout=(np.abs(offsets[:,0])<=1)&(np.abs(offsets[:,1])<=1)
    aimg=reference.astype(np.float64)/255.;bimg=target.astype(np.float64)/255.;gy,gx=np.gradient(bimg)
    rv=reference_visible.astype(np.float32);tv=target_visible.astype(np.float32)
    positions=initial.copy();valid=np.zeros(len(points),bool);status=np.full(len(points),'pending',object)
    gain=np.full(len(points),np.nan);bias=gain.copy();center_error=gain.copy();texture=gain.copy();visible_fraction=gain.copy()
    for top in range(0,len(points),256):
        end=min(len(points),top+256);p=points[top:end];q=positions[top:end].copy();n=len(p)
        raw=sample(aimg,p,offsets);ref_ok=sample(rv,p,offsets)>.999
        ref_ok[:,heldout]=False;weights=ref_ok.astype(np.float64);count=weights.sum(1)
        mean=(raw*weights).sum(1)/np.maximum(count,1);std=np.sqrt(np.maximum(0,(raw*raw*weights).sum(1)/np.maximum(count,1)-mean*mean))
        r=(raw-mean[:,None])/np.maximum(std,1e-12)[:,None]
        t=sample(bimg,q,offsets);a=(r*(t-t.mean(1)[:,None])).mean(1);b=t.mean(1)
        ok=bounded(p,reference.shape)&bounded(q,target.shape)&(count>=MIN_FRACTION*SIDE**2)&(std>1e-6)
        why=np.where(ok,'pending','reference_or_initial_patch_unobservable').astype(object);active=ok.copy()
        for _ in range(40):
            if not active.any():break
            observed=sample(tv,q,offsets)>.999;common=ref_ok&observed;num=common.sum(1)
            supported=(num>=MIN_FRACTION*SIDE**2)&bounded(q,target.shape)
            why[active&~supported]='source_patch_obscured_or_out_of_bounds';ok &= supported;active &= supported
            t=sample(bimg,q,offsets);dx=sample(gx,q,offsets);dy=sample(gy,q,offsets)
            residual=t-a[:,None]*r-b[:,None];jac=np.stack([dx,dy,-r,-np.ones_like(r)],axis=-1)
            weight=common.astype(np.float64);normal=np.einsum('npi,npj,np->nij',jac,jac,weight)
            eigen=np.linalg.eigvalsh(normal);rank=eigen[:,0]>np.maximum(1e-10,eigen[:,-1]*1e-8)
            why[active&~rank]='rank_deficient_texture';ok &=rank;active &=rank
            safe=normal.copy();safe[~active]=np.eye(4);rhs=np.einsum('npi,np,np->ni',jac,residual,weight);rhs[~active]=0
            step=-np.linalg.solve(safe,rhs[...,None])[...,0];step/=np.maximum(1.,np.linalg.norm(step[:,:2],axis=1))[:,None]
            q+=step[:,:2];a+=step[:,2];b+=step[:,3]
            converged=(np.linalg.norm(step[:,:2],axis=1)<=.0002)&(np.max(np.abs(step[:,2:]),axis=1)<=1e-5);active &=~converged
        why[active]='iteration_limit_not_evidence';ok &=~active
        positive=np.isfinite(q).all(1)&np.isfinite(a)&np.isfinite(b)&(a>0)&bounded(q,target.shape)
        why[ok&~positive]='invalid_or_nonpositive_gain';ok &=positive
        common=(sample(tv,q,offsets)>.999)&ref_ok
        # The fitted 3x3 centre was withheld. Validate its actual centre value.
        center=np.zeros((1,2),np.float32);rcenter=(sample(aimg,p,center)[:,0]-mean)/np.maximum(std,1e-12)
        tcenter=sample(bimg,q,center)[:,0];error=np.abs(tcenter-(a*rcenter+b))*255
        raw_source=sample(bimg,q,offsets).reshape(n,SIDE,SIDE);raw_ref=raw.reshape(n,SIDE,SIDE);mask=common.reshape(n,SIDE,SIDE)
        ax=(raw_ref[:,1:-1,2:]-raw_ref[:,1:-1,:-2])*.5;ay=(raw_ref[:,2:,1:-1]-raw_ref[:,:-2,1:-1])*.5
        bx=(raw_source[:,1:-1,2:]-raw_source[:,1:-1,:-2])*.5;by=(raw_source[:,2:,1:-1]-raw_source[:,:-2,1:-1])*.5
        m=mask[:,1:-1,1:-1]&mask[:,1:-1,2:]&mask[:,1:-1,:-2]&mask[:,2:,1:-1]&mask[:,:-2,1:-1]
        aa=((ax*ax+ay*ay)*m).sum((1,2));bb=((bx*bx+by*by)*m).sum((1,2));ab=((ax*bx+ay*by)*m).sum((1,2));corr=ab/np.maximum(np.sqrt(aa*bb),1e-12)
        corr[(aa<.003**2*np.maximum(m.sum((1,2)),1))|(bb<.003**2*np.maximum(m.sum((1,2)),1))]=np.nan
        center_observed=(sample(rv,p,center)[:,0]>.999)&(sample(tv,q,center)[:,0]>.999)
        why[ok&~center_observed]='center_obscured';ok &=center_observed;why[ok]='measured'
        positions[top:end]=q;valid[top:end]=ok;status[top:end]=why;gain[top:end]=a/np.maximum(std,1e-12);bias[top:end]=(b-a*mean/np.maximum(std,1e-12))*255
        center_error[top:end]=error;texture[top:end]=corr;visible_fraction[top:end]=common.mean(1)
    return positions.astype(np.float32),valid,{'status':status,'gain':gain,'offset_codes':bias,'heldout_center_error_codes':center_error,'gradient_agreement':texture,'common_visible_fraction':visible_fraction}
