"""A wide visible2Dstrip can interpolate inside its hull, never outside it."""
import json,numpy as np
from background_layers import VisibleBackgroundLayers
y,x=np.mgrid[200:281:10,30:1891:30];p=np.column_stack([x.ravel(),y.ravel()]).astype(float);q=p+[1.25,-.125]
m=VisibleBackgroundLayers(p,q,(1080,1920),discovery=np.ones(len(p),bool))
y,x=np.mgrid[215:265:5,120:1800:15];points=np.column_stack([x.ravel(),y.ravel()]);r=m.predict(points)
outside=m.predict(np.array([[900.,500.],[900.,190.]]))
error=np.linalg.norm(r['mapping']-(points+[1.25,-.125]),axis=-1)
print(json.dumps({'fit_anchors':len(p),'interior_required':len(points),'interior_supported':int(r['supported'].sum()),
 'outside_supported':int(outside['supported'].sum()),'max_error':float(np.nanmax(error)) if np.isfinite(error).any() else None}),flush=True)
assert r['supported'].all() and np.isfinite(error).all() and error.max()<=.5,'Old global-isotropy rejection hid actually observable in-hull background'
assert not outside['supported'].any(),'A valid background strip must not authorize extrapolation into an unobserved ground plane'
