"""One continuous mesh per owned background layer, no foreground pixel flow."""
import numpy as np
from mesh_cache import _restore

class CompiledBackgroundMap:
    def __init__(self,model):
        self.empty=model.ownership is None
        if self.empty:return
        p=model.ownership.p;tri=model.ownership.tri;labels=model.owner_labels.copy()
        # Each observed background vertex has exactly one source-layer value.
        # Mixed-material triangles are holes, never blended or extrapolated.
        q=np.full_like(p,np.nan);lookup={}
        for j,row in enumerate(model.models):
            m=row['mesh']
            for a,b in zip(m.p,m.q):
                key=tuple(map(float,a))
                if key in lookup and np.linalg.norm(lookup[key]-b)>.5:lookup[key]=np.full(2,np.nan)
                elif key not in lookup:lookup[key]=b
        for i,a in enumerate(p):q[i]=lookup[tuple(map(float,a))]
        labels[~np.isfinite(q[tri]).all(axis=(1,2))]=-1
        quality=labels>=0;a=p[tri];b=q[tri]
        for i in np.flatnonzero(quality):
            basis=np.column_stack([a[i,1]-a[i,0],a[i,2]-a[i,0]])
            J=np.column_stack([b[i,1]-b[i,0],b[i,2]-b[i,0]])@np.linalg.inv(basis)
            scales=np.linalg.svd(J,compute_uv=False);angle=abs(np.degrees(np.arctan2(J[1,0]-J[0,1],J[0,0]+J[1,1])))
            quality[i]=bool(np.linalg.det(J)>0 and scales.min()>=.98 and scales.max()<=1.02
                and scales.max()/max(scales.min(),1e-12)<=1.035 and angle<=1.5
                and np.linalg.norm(b[i]-a[i],axis=1).max()<=32)
        # Invalid ownership values only populate storage; they are never
        # returned as a usable map or accepted observation.
        stored=np.where(np.isfinite(q),q,p)
        arrays={'p':p,'q':stored,'tri':tri,'quality':quality,'affine':np.eye(2,3)}
        self.mesh=_restore(arrays,'');self.labels=labels;self.valid_triangles=quality

    def predict(self,points):
        points=np.asarray(points,np.float64);mapping=np.full_like(points,np.nan);supported=np.zeros(len(points),bool);layer=np.full(len(points),-1,np.int16)
        finite=np.isfinite(points).all(1)
        if self.empty or not finite.any():return {'mapping':mapping,'supported':supported,'layer':layer}
        out,ok,_,tri=self.mesh.predict(points[finite]);ids=np.flatnonzero(finite);valid=tri>=0
        owned=np.zeros(len(tri),bool);owned[valid]=self.labels[tri[valid]]>=0
        mapping[ids[owned]]=out[owned];supported[ids]=ok&owned
        layer[ids[owned]]=self.labels[tri[owned]]
        return {'mapping':mapping,'supported':supported,'layer':layer}

    def rasterize(self,box):
        x,y,r,b=box;h,w=b-y,r-x;mapping=np.full((h,w,2),np.nan,np.float64)
        supported=np.zeros((h,w),bool);invalid=np.zeros((h,w),bool);layer=np.full((h,w),-1,np.int16)
        if self.empty:return {'mapping':mapping,'supported':supported,'layer':layer}
        m=self.mesh
        for i,triangle in enumerate(m.a):
            lo=np.maximum(np.floor(triangle.min(0)).astype(int),[x,y]);hi=np.minimum(np.ceil(triangle.max(0)).astype(int),[r-1,b-1])
            if np.any(lo>hi):continue
            yy,xx=np.mgrid[lo[1]:hi[1]+1,lo[0]:hi[0]+1];dx=xx-m.a[i,0,0];dy=yy-m.a[i,0,1]
            u=(dx*m.e2[i,1]-dy*m.e2[i,0])/m.det[i];v=(m.e1[i,0]*dy-m.e1[i,1]*dx)/m.det[i]
            inside=(u>=-1e-7)&(v>=-1e-7)&(u+v<=1+1e-7)
            sy=slice(lo[1]-y,hi[1]+1-y);sx=slice(lo[0]-x,hi[0]+1-x)
            if not self.valid_triangles[i]:invalid[sy,sx]|=inside;continue
            value=m.b[i,0]+u[...,None]*(m.b[i,1]-m.b[i,0])+v[...,None]*(m.b[i,2]-m.b[i,0])
            target=mapping[sy,sx];target[inside]=value[inside];supported[sy,sx]|=inside;layer[sy,sx][inside]=self.labels[i]
        supported&=~invalid;mapping[~supported]=np.nan;layer[~supported]=-1
        return {'mapping':mapping,'supported':supported,'layer':layer}
