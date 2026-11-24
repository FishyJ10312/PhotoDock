"""Native floating-point correspondence observations; never clean-background truth."""
import numpy as np

def sample(field, points):
    """Exact bilinear pixel-centre sampling; outside/NaN stays invalid."""
    p=np.asarray(points,np.float64);h,w=field.shape[:2]
    valid=np.isfinite(p).all(-1)&(p[:,0]>=0)&(p[:,0]<=w-1)&(p[:,1]>=0)&(p[:,1]<=h-1)
    x=np.clip(np.nan_to_num(p[:,0]),0,w-1);y=np.clip(np.nan_to_num(p[:,1]),0,h-1)
    ix=np.minimum(np.floor(x).astype(np.int64),w-2);iy=np.minimum(np.floor(y).astype(np.int64),h-2)
    fx=x-ix;fy=y-iy
    shape=(-1,)+(1,)*(field.ndim-2)
    result=np.zeros((len(p),)+field.shape[2:],np.float64)
    for dx,dy,weight in [(0,0,(1-fx)*(1-fy)),(1,0,fx*(1-fy)),(0,1,(1-fx)*fy),(1,1,fx*fy)]:
        result+=np.asarray(field[iy+dy,ix+dx],np.float64)*weight.reshape(shape)
    valid&=np.isfinite(result).reshape(len(p),-1).all(-1)
    return result,valid

def footprint_clear(blocked,points):
    value,valid=sample(np.asarray(blocked,np.float32),points)
    return valid&(value==0)

def context_supported(support,points):
    return footprint_clear(~np.asarray(support,bool),points)

def project(matrix,points):
    p=np.asarray(points,np.float64);a=np.asarray(matrix,np.float64)
    # Native coordinates are a narrow3column operation. Explicit arithmetic
    # avoids the local BLAS small-GEMM floating-flag defect without suppressing
    # legitimate nonfinite geometry or changing any registration parameters.
    h=np.column_stack([p[:,0]*a[j,0]+p[:,1]*a[j,1]+a[j,2] for j in range(3)])
    return h[:,:2]/h[:,2:3]

def observe(forward,backward,forward_support,backward_support,points):
    delta,valid=sample(forward,points);end=np.asarray(points)+delta
    reverse,backvalid=sample(backward,end)
    cycle=np.linalg.norm(delta+reverse,axis=-1)
    supported=valid&backvalid&context_supported(forward_support,points)&context_supported(backward_support,end)
    cycle=np.where(valid&backvalid,cycle,np.inf)
    return end,cycle,supported
