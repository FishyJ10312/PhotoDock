"""Overlapping motion agreement must not duplicate one physical anchor."""
import json,numpy as np
from background_layers import VisibleBackgroundLayers
y,x=np.mgrid[20:801:20,20:441:20];left=np.column_stack([x.ravel(),y.ravel()]).astype(float)
y,x=np.mgrid[20:801:20,560:1001:20];right=np.column_stack([x.ravel(),y.ravel()]).astype(float)
p=np.concatenate([left,right]);q=p.copy();q[len(left):,0]+=(right[:,1]-400)*.005
m=VisibleBackgroundLayers(p,q,(840,1100),discovery=np.ones(len(p),bool))
y,x=np.mgrid[340:461:5,80:381:5];query=np.column_stack([x.ravel(),y.ravel()]);r=m.predict(query)
members=[i for model in m.models for i in model['mesh_anchor_indices']];duplicates=len(members)-len(set(members))
error=np.linalg.norm(r['mapping']-query,axis=-1)
print(json.dumps({'layers':len(m.models),'duplicated_physical_knots':duplicates,'required_queries':len(query),'supported':int(r['supported'].sum()),'max_finite_error':float(np.nanmax(error)) if np.isfinite(error).any() else None}),flush=True)
assert duplicates==0,'A single observed background anchor was assigned to several motion layers'
assert r['supported'].all() and np.isfinite(error).all() and error.max()<=.5,'Equivalent overlapping motions punched a false unknown hole in visible background'
