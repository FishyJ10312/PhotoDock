"""The actual5196-point cohort triggers false BLAS warnings with small GEMM."""
from pathlib import Path
import json,numpy as np
from dense_evidence import project
Q=Path(__file__).resolve().parent
plan=json.loads((Q/'fixed-plan-before-inference.json').read_text());pair=plan['pairs'][0]
p=np.load(pair['observation_path'])['start'];rows=plan['scenes']['a']['frames']
H=np.linalg.inv(np.array(rows['1']['base_source_to_main']))@np.array(rows['0']['base_source_to_main'])
with np.errstate(all='raise'):
 actual=project(H,p)
 expected=np.column_stack([p[:,0]*H[j,0]+p[:,1]*H[j,1]+H[j,2] for j in range(3)])
 expected=expected[:,:2]/expected[:,2:3]
 assert np.isfinite(actual).all() and np.max(np.abs(actual-expected))<1e-12
print('PASS actual5196-point cohort finite exact explicit projection; floating errors remain enabled')
