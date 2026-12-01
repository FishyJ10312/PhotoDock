"""Reject hidden footprint contamination, native-coordinate and cycle mistakes."""
from pathlib import Path
import json,numpy as np
from dense_evidence import sample,footprint_clear,project,observe
Q=Path(__file__).resolve().parent;rows=[]
b=np.zeros((8,8),bool);b[3,4]=True
assert not footprint_clear(b,np.array([[3.00001,3.]]))[0]
assert footprint_clear(b,np.array([[3.,3.]]))[0]
rows.append('positive tiny neighbour weight blocks source, zero weight does not')
assert not footprint_clear(b,np.array([[-.001,3.],[8.,3.],[np.nan,3.]])).any()
rows.append('outside and nonfinite coordinates remain unknown')
y,x=np.mgrid[:8,:8];v=x+2*y;z,ok=sample(v,np.array([[3.125,2.25],[7.,7.]]))
assert ok.all() and np.allclose(z,[7.625,21.],atol=1e-12)
rows.append('native bilinear centres preserve subpixel ramp and final pixel')
H=np.array([[1.01,.03,1.2],[-.02,.99,-.7],[.0001,.0002,1.]])
p=np.array([[0.,0.],[3.2,2.1],[6.,6.]])
assert np.max(np.linalg.norm(project(np.linalg.inv(H),project(H,p))-p,axis=-1))<1e-12
rows.append('source-to-main transform inverted in the right direction')
f=np.zeros((8,8,2),np.float32);f[...,0]=2;back=-f;s=np.ones((8,8),bool)
end,cycle,supported=observe(f,back,s,s,np.array([[2.25,2.25]]))
assert np.allclose(end,[[4.25,2.25]]) and cycle[0]==0 and supported[0]
back[...,0]=-1.5;_,cycle,_=observe(f,back,s,s,np.array([[2.25,2.25]]))
assert cycle[0]==.5
rows.append('actual independent backward field detects failed0.3px cycle')
p=Q/'native-evidence-controls-first.json';assert not p.exists()
p.write_text(json.dumps({'generated_contract_controls_only':True,'controls':rows,'count':len(rows)},indent=2)+'\n')
print(json.dumps(rows,indent=2))
