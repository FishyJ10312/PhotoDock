"""Actual fixed B23 stencil: foreground flow must not become background motion."""
from pathlib import Path
import argparse,json,sys
import numpy as np
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path.insert(0,str(W/'qa/v0625-real-dense-correspondence'))
from dense_evidence import sample,project
p=argparse.ArgumentParser();p.add_argument('--candidate',type=Path);args=p.parse_args()
plan=json.loads((W/'qa/v0625-real-dense-correspondence/fixed-plan-before-inference.json').read_text())
H=np.asarray(plan['scenes']['b']['frames']['23']['base_source_to_main'])
if args.candidate:
 a=np.load(args.candidate);mapped=a['mapping'];supported=a['supported']
 assert mapped.shape==(195,260,2) and supported.all(),'All fixed50700queries need real background support, not rejection/identity padding'
else:
 flow=np.load(W/'qa/v0625-real-dense-correspondence/dense-first/b-23-00/forward.npz')['flow']
 yy,xx=np.mgrid[470:665,180:440];grid=np.column_stack([xx.ravel(),yy.ravel()]);points=project(np.linalg.inv(H),grid)
 delta,valid=sample(flow,points);assert valid.all();mapped=(points+delta).reshape(195,260,2)
dx_y,dx_x=np.gradient(mapped[...,0]);dy_y,dy_x=np.gradient(mapped[...,1]);det=dx_x*dy_y-dx_y*dy_x
bad=int((det<=0).sum());print(json.dumps({'fixed_window':[180,470,440,665],'mapped_pixels':int(mapped.shape[0]*mapped.shape[1]),'nonpositive_mapping_Jacobian':bad,'complete_removal_proven':False}),flush=True)
assert bad==0,'Background mapping folds into the visible stroller/legs shape'
