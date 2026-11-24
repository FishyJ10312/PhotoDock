"""Visible-background motion layers with continuous regularized affine meshes.

No foreground flow, RGB, mask growth, colour correction or inpainting enters
this module. Anchors must already have independently bound visible footprints.
Maps are proposals; no-shadow source evidence remains a separate requirement.
"""
import cv2
import numpy as np

REVISION='visible-background-layer-mesh-v6-local-compatible-ownership'

def apply(H,p):
    a=np.asarray(H,np.float64);p=np.asarray(p,np.float64)
    if a.shape==(2,3):a=np.vstack([a,[0,0,1]])
    z=np.column_stack([p[:,0]*a[j,0]+p[:,1]*a[j,1]+a[j,2] for j in range(3)])
    return z[:,:2]/z[:,2:3]

def _two_dimensional(p):
    if len(p)<3:return False
    eigen=np.linalg.eigvalsh(np.cov(np.asarray(p).T))
    return bool(eigen[0]>=1 and eigen[0]/max(eigen[1],1e-12)>=.04
                and cv2.contourArea(cv2.convexHull(np.asarray(p,np.float32)))>=256)

def _mesh_observable(p):
    # A mesh interpolates only inside observed triangles. Unlike a global
    # affine extrapolation, interior positional uncertainty is a convex
    # combination of vertex uncertainty; covariance isotropy is irrelevant.
    # Keep actual2Drank/area and every local-Jacobian and external error gate.
    if len(p)<3:return False
    eigen=np.linalg.eigvalsh(np.cov(np.asarray(p).T))
    return bool(eigen[0]>=1 and cv2.contourArea(cv2.convexHull(np.asarray(p,np.float32)))>=256)

class BackgroundMesh:
    def __init__(self,p,q,affine,shape):
        h,w=shape;p=np.asarray(p,np.float32);q=np.asarray(q,np.float64)
        keep=(p[:,0]>=1)&(p[:,0]<w-1)&(p[:,1]>=1)&(p[:,1]<h-1)
        p,q=p[keep],q[keep]
        # Repeated feature orientations do not provide independent vertices.
        unique,first=np.unique(p,axis=0,return_index=True);p=unique;q=q[first]
        self.p=p.astype(np.float64);self.affine=np.asarray(affine,np.float64)
        subdiv=cv2.Subdiv2D((0,0,w,h));subdiv.insert([tuple(map(float,v)) for v in p])
        lookup={tuple(map(float,v)):i for i,v in enumerate(p)};tri=[]
        for t in subdiv.getTriangleList().reshape(-1,3,2):
            ids=[lookup.get(tuple(map(float,v))) for v in t]
            if None not in ids and len(set(ids))==3:tri.append(ids)
        self.tri=np.asarray(tri,np.int32).reshape(-1,3)
        if not len(tri):raise ValueError('No supported background triangles')
        edges=np.unique(np.sort(np.concatenate([self.tri[:,[0,1]],self.tri[:,[1,2]],self.tri[:,[0,2]]]),axis=1),axis=0)
        observed=q-apply(affine,self.p);residual=observed.copy();degree=np.zeros(len(p),np.float64)
        np.add.at(degree,edges[:,0],1);np.add.at(degree,edges[:,1],1)
        # Fixed background-geometry regularizer, not output-image smoothing.
        for _ in range(40):
            total=np.zeros_like(residual)
            np.add.at(total,edges[:,0],residual[edges[:,1]])
            np.add.at(total,edges[:,1],residual[edges[:,0]])
            residual=(observed+4*total)/(1+4*degree[:,None])
        self.q=apply(affine,self.p)+residual
        a=self.p[self.tri];b=self.q[self.tri]
        self.a=a;self.b=b;self.e1=a[:,1]-a[:,0];self.e2=a[:,2]-a[:,0]
        self.det=self.e1[:,0]*self.e2[:,1]-self.e1[:,1]*self.e2[:,0]
        good=np.abs(self.det)>1e-8
        self.quality=np.zeros(len(tri),bool);self.triangle_J=np.full((len(tri),2,2),np.nan)
        for i in np.flatnonzero(good):
            basis=np.column_stack([self.e1[i],self.e2[i]])
            J=np.column_stack([b[i,1]-b[i,0],b[i,2]-b[i,0]])@np.linalg.inv(basis)
            scales=np.linalg.svd(J,compute_uv=False)
            angle=abs(np.degrees(np.arctan2(J[1,0]-J[0,1],J[0,0]+J[1,1])))
            self.triangle_J[i]=J
            self.quality[i]=bool(np.linalg.det(J)>0 and scales.min()>=.98 and scales.max()<=1.02
                and scales.max()/max(scales.min(),1e-12)<=1.035 and angle<=1.5
                and np.linalg.norm(b[i]-a[i],axis=1).max()<=32)
        self.bins={};self.bin_side=128
        for i,t in enumerate(a):
            low=np.floor(t.min(0)/self.bin_side).astype(int);high=np.floor(t.max(0)/self.bin_side).astype(int)
            for y in range(low[1],high[1]+1):
                for x in range(low[0],high[0]+1):self.bins.setdefault((x,y),[]).append(i)

    def predict(self,points):
        p=np.asarray(points,np.float64);out=np.full_like(p,np.nan);quality=np.zeros(len(p),bool)
        score=np.full(len(p),np.inf);triangle=np.full(len(p),-1,np.int32)
        cells=np.floor(p/self.bin_side).astype(np.int32)
        for cell in np.unique(cells,axis=0):
            take=np.flatnonzero(np.all(cells==cell,axis=1));ids=np.asarray(self.bins.get(tuple(cell),[]),np.int32)
            if not len(ids):continue
            for start in range(0,len(take),1024):
                ix=take[start:start+1024];delta=p[ix,None,:]-self.a[ids,0]
                u=(delta[...,0]*self.e2[ids,1]-delta[...,1]*self.e2[ids,0])/self.det[ids]
                v=(self.e1[ids,0]*delta[...,1]-self.e1[ids,1]*delta[...,0])/self.det[ids]
                inside=(u>=-1e-7)&(v>=-1e-7)&(u+v<=1+1e-7)
                anyhit=inside.any(1);which=inside.argmax(1);rows=np.flatnonzero(anyhit);chosen=ids[which[rows]];actual=ix[rows]
                uu=u[rows,which[rows],None];vv=v[rows,which[rows],None]
                b=self.b[chosen];out[actual]=b[:,0]+uu*(b[:,1]-b[:,0])+vv*(b[:,2]-b[:,0])
                quality[actual]=self.quality[chosen];triangle[actual]=chosen
                score[actual]=np.linalg.norm(self.a[chosen]-p[actual,None,:],axis=-1).max(1)
        return out,quality,score,triangle

class VisibleBackgroundLayers:
    def __init__(self,p,q,shape,*,discovery):
        p=np.asarray(p,np.float64);q=np.asarray(q,np.float64);discovery=np.asarray(discovery,bool)
        if p.shape!=q.shape or p.shape[1:]!=(2,) or discovery.shape!=(len(p),):raise ValueError('Bound native background anchors and frozen roles required')
        if not np.isfinite(p).all() or not np.isfinite(q).all():raise ValueError('Nonfinite background anchors')
        self.models=[];self.rejected_components=[];self.all_anchor_count=len(p);remaining=np.flatnonzero(discovery);self.shape=shape
        self.discovery=discovery.copy()
        for layer in range(4):
            if len(remaining)<12:break
            cv2.setRNGSeed(62601+layer)
            affine,inliers=cv2.estimateAffine2D(p[remaining],q[remaining],method=cv2.RANSAC,
                ransacReprojThreshold=.25,maxIters=5000,confidence=.999,refineIters=10)
            if affine is None or inliers is None:break
            ids=remaining[inliers.ravel().astype(bool)]
            if len(ids)<12:break
            if not _mesh_observable(p[ids]):
                self.rejected_components.append({'reason':'dominant_component_not_two_dimensional','indices':ids.tolist()})
                remaining=remaining[~inliers.ravel().astype(bool)]
                continue # Keep the same2Dgate; test the remaining independent layer.
            # Discovery chooses the layer parameters. All separately observed
            # visible knots agreeing with that frozen layer constrain its mesh;
            # external old challenges and analytical pixel GT never enter here.
            agreed=np.flatnonzero(np.linalg.norm(apply(affine,p)-q,axis=1)<=.25)
            try:mesh=BackgroundMesh(p[agreed],q[agreed],affine,shape)
            except (ValueError,cv2.error,np.linalg.LinAlgError) as exc:
                self.rejected_components.append({'reason':'mesh_not_observable','message':str(exc),'indices':ids.tolist()})
                remaining=remaining[~inliers.ravel().astype(bool)]
                continue
            self.models.append({'mesh':mesh,'discovery_indices':ids,'mesh_anchor_indices':agreed,'affine':affine})
            remaining=remaining[~inliers.ravel().astype(bool)]
        self.unmodeled_discovery_indices=remaining
        # One observed physical anchor can constrain only one motion layer.
        # Keep the original disjoint seed ownership, then assign other visible
        # observations once to the first agreeing consensus. No correspondence
        # threshold or validation point is changed by this partition.
        owner=np.full(len(p),-1,np.int16)
        for j,row in enumerate(self.models):owner[row['discovery_indices']]=j
        for j,row in enumerate(self.models):
            agree=np.linalg.norm(apply(row['affine'],p)-q,axis=1)<=.25
            owner[(owner<0)&agree]=j
        rebuilt=[]
        for j,row in enumerate(self.models):
            agreed=np.flatnonzero(owner==j)
            try:mesh=BackgroundMesh(p[agreed],q[agreed],row['affine'],shape)
            except (ValueError,cv2.error,np.linalg.LinAlgError) as exc:
                self.rejected_components.append({'reason':'exclusive_mesh_not_observable','message':str(exc),'indices':agreed.tolist()});continue
            rebuilt.append({**row,'mesh':mesh,'mesh_anchor_indices':agreed})
        self.models=rebuilt
        self.ownership=None;self.owner_labels=None
        if self.models:
            combined=np.concatenate([m['mesh'].p for m in self.models])
            ids=np.concatenate([np.full(len(m['mesh'].p),i,np.int16) for i,m in enumerate(self.models)])
            lookup={}
            for point,label in zip(combined,ids):
                key=tuple(map(float,point));lookup[key]=int(label) if key not in lookup else (int(label) if lookup[key]==label else -1)
            self.ownership=BackgroundMesh(combined,combined,np.eye(2,3),shape)
            labels=np.array([lookup[tuple(map(float,p))] for p in self.ownership.p],np.int16)
            triple=labels[self.ownership.tri]
            self.owner_labels=np.where((triple[:,0]>=0)&np.all(triple==triple[:,:1],axis=1),triple[:,0],-1)
            # Different seed-consensus labels can describe the same local
            # background motion. Join only when every involved affine agrees
            # at every triangle vertex within the unchanged0.5px gate. Vertex
            # source positions stay observed/regularized, never averaged.
            for i in np.flatnonzero((self.owner_labels<0)&np.all(triple>=0,axis=1)):
                kinds=np.unique(triple[i]);vertices=self.ownership.p[self.ownership.tri[i]]
                maps=[apply(self.models[int(k)]['affine'],vertices) for k in kinds]
                maximum=max(np.linalg.norm(a-b,axis=-1).max() for j,a in enumerate(maps) for b in maps[:j])
                if maximum<=.5:self.owner_labels[i]=int(kinds.min())

    def predict(self,points):
        # The exact same owned mesh serves point validation and raster export.
        from compiled_background_map import CompiledBackgroundMap
        if not hasattr(self,'_compiled'):self._compiled=CompiledBackgroundMap(self)
        result=self._compiled.predict(points)
        result['conflict']=(result['layer']<0)&np.isfinite(result['mapping']).all(1)
        return result
    def summary(self):
        return {'revision':REVISION,'background_anchor_count':self.all_anchor_count,
            'layers':[{'discovery_indices':m['discovery_indices'].tolist(),'mesh_anchor_indices':m['mesh_anchor_indices'].tolist(),'affine':m['affine'].tolist(),
                'knots':len(m['mesh'].p),'triangles':len(m['mesh'].tri),
                'qualified_topology_triangles':int(m['mesh'].quality.sum())} for m in self.models],
            'unmodeled_discovery_indices_retained_as_challenges':self.unmodeled_discovery_indices.tolist(),
            'rejected_components_remain_unqualified_and_in_validation':getattr(self,'rejected_components',[]),
            'foreground_motion_or_RGB_consumed':False,'maps_do_not_certify_visibility_or_unshadowed_RGB':True}
