"""A dominant unobservable strip must not hide a separate visible2Dplane."""
from pathlib import Path
import numpy as np,json
from background_layers import VisibleBackgroundLayers
Q=Path(__file__).resolve().parent;rng=np.random.default_rng(62619)
line=np.column_stack([rng.uniform(25,1880,3000),rng.uniform(24,24.1,3000)])
y,x=np.mgrid[320:1001:110,160:1801:160];plane=np.column_stack([x.ravel(),y.ravel()]).astype(float)
p=np.concatenate([line,plane]);q=p.copy();q[:len(line),0]+=1;q[len(line):,0]+=12
m=VisibleBackgroundLayers(p,q,(1080,1920),discovery=np.ones(len(p),bool))
yy,xx=np.mgrid[450:850:20,400:1400:20];query=np.column_stack([xx.ravel(),yy.ravel()]);result=m.predict(query)
valid=result['supported'];error=np.linalg.norm(result['mapping']-(query+[12,0]),axis=-1)
print(json.dumps({'dominant_strip':len(line),'genuine_plane':len(plane),'layers':len(m.models),'required_queries':len(query),
 'supported':int(valid.sum()),'unmapped_queries':int((~np.isfinite(error)).sum()),'all_errors_le0_5':bool(np.isfinite(error).all() and (error<=.5).all())}),flush=True)
assert valid.all() and np.isfinite(error).all() and error.max()<=.5,'An unobservable dominant layer prevented the valid background plane from being tested'
