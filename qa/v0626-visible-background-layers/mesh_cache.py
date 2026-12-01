"""Numeric motion-cache transport; restore exact meshes without fitting again."""
import numpy as np
from background_layers import BackgroundMesh,VisibleBackgroundLayers

def pack(model):
    a={'shape':np.array(model.shape),'anchor_count':np.array(model.all_anchor_count),
       'discovery':model.discovery,'remaining':model.unmodeled_discovery_indices,'count':np.array(len(model.models))}
    for i,row in enumerate(model.models):
        a[f'{i}-discovery_indices']=row['discovery_indices'];a[f'{i}-anchor_indices']=row['mesh_anchor_indices']
        for key,value in _pack_mesh(row['mesh']).items():a[f'{i}-{key}']=value
    if model.ownership is not None:
        for key,value in _pack_mesh(model.ownership).items():a['owner-'+key]=value
        a['owner-labels']=model.owner_labels
    return a

def _pack_mesh(m):
    return {'p':m.p,'q':m.q,'tri':m.tri,'quality':m.quality,'affine':m.affine}

def _restore(a,prefix):
    m=BackgroundMesh.__new__(BackgroundMesh)
    for key in ['p','q','tri','quality','affine']:setattr(m,key,np.asarray(a[prefix+key]))
    assert m.p.shape==m.q.shape and np.isfinite(m.p).all() and np.isfinite(m.q).all()
    assert m.tri.ndim==2 and m.tri.shape[1]==3 and m.tri.min()>=0 and m.tri.max()<len(m.p)
    m.a=m.p[m.tri];m.b=m.q[m.tri];m.e1=m.a[:,1]-m.a[:,0];m.e2=m.a[:,2]-m.a[:,0]
    m.det=m.e1[:,0]*m.e2[:,1]-m.e1[:,1]*m.e2[:,0];assert (np.abs(m.det)>1e-8).all()
    m.bins={};m.bin_side=128
    for i,t in enumerate(m.a):
        low=np.floor(t.min(0)/128).astype(int);high=np.floor(t.max(0)/128).astype(int)
        for y in range(low[1],high[1]+1):
            for x in range(low[0],high[0]+1):m.bins.setdefault((x,y),[]).append(i)
    return m

def unpack(a):
    m=VisibleBackgroundLayers.__new__(VisibleBackgroundLayers)
    m.shape=tuple(a['shape']);m.all_anchor_count=int(a['anchor_count']);m.discovery=np.asarray(a['discovery']);m.unmodeled_discovery_indices=np.asarray(a['remaining'])
    m.models=[];m.ownership=None;m.owner_labels=None
    for i in range(int(a['count'])):
        mesh=_restore(a,f'{i}-');m.models.append({'mesh':mesh,'affine':mesh.affine,
            'discovery_indices':np.asarray(a[f'{i}-discovery_indices']),'mesh_anchor_indices':np.asarray(a[f'{i}-anchor_indices'])})
    if m.models:m.ownership=_restore(a,'owner-');m.owner_labels=np.asarray(a['owner-labels'])
    return m
