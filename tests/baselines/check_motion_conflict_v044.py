"""Known two-plane motions, synthesized from seeded charts; no real photos."""
import json
import sys
import time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(Path(__file__).resolve().parent))
import cv2
import numpy as np
from reproduce_long_v04 import scene,endpoint_error
from alignment_baseline_v043 import estimate_alignment as previous
from stacking import estimate_alignment as current


def pair(seed,axis='vertical'):
    a=scene(seed)
    positive=np.float32([[1,0,4],[0,1,0]])
    negative=np.float32([[1,0,-4],[0,1,0]])
    b=cv2.warpAffine(a,positive,(640,480))
    other=cv2.warpAffine(a,negative,(640,480))
    if axis=='vertical':
        b[:,320:]=other[:,320:];roi=[.5,0,1,1]
    else:
        b[240:]=other[240:];roi=[0,.5,1,1]
    return a,b,cv2.invertAffineTransform(positive),cv2.invertAffineTransform(negative),roi


def controls(seed):
    a=scene(seed)
    t=cv2.getRotationMatrix2D((320,240),.7,1.001);t[:,2]+=[3.3,-2.4]
    b=cv2.warpAffine(a,t,(640,480))
    yield 'single-camera-motion',a,b,cv2.invertAffineTransform(t),None
    b=b.copy();b[160:240,190:290]=scene(seed+1)[160:240,190:290]
    yield 'small-moving-region',a,b,cv2.invertAffineTransform(t),None


def run():
    conflicts=[];allowed=[]
    for seed in (4301,4319,4337,4349,4363,4373):
        for axis in ('vertical','horizontal'):
            a,b,first,second,roi=pair(seed,axis)
            row={'seed':seed,'split':axis}
            for label,fn in [('v043',previous),('v044',current)]:
                start=time.monotonic()
                try:
                    m,r=fn(a,b)
                    row[label]={'accepted':True,'worst_plane_error_px':max(endpoint_error(m,t,a.shape) for t in (first,second))}
                except ValueError as e:row[label]={'accepted':False,'reason':str(e)}
                row[label]['seconds']=time.monotonic()-start
            conflicts.append(row)
            m,r=current(a,b,roi)
            allowed.append({'case':'explicit-protection','seed':seed,'split':axis,'error_px':endpoint_error(m,first,a.shape), 'diagnostics':r})
        for name,a,b,truth,roi in controls(seed):
            old,_=previous(a,b,roi);m,r=current(a,b,roi)
            allowed.append({'case':name,'seed':seed,'error_px':endpoint_error(m,truth,a.shape),'change_from_previous_px':endpoint_error(m,old,a.shape),'diagnostics':r})
    summary={'previous_false_accepts':sum(r['v043']['accepted'] for r in conflicts),'new_false_accepts':sum(r['v044']['accepted'] for r in conflicts),'conflict_cases':len(conflicts),'valid_cases':len(allowed),'max_valid_error_px':max(r['error_px'] for r in allowed),
             'median_conflict_seconds':{v:float(np.median([r[v]['seconds'] for r in conflicts])) for v in ('v043','v044')}}
    result={'scope':'Generated two-plane motion guard only. Cannot distinguish parallax from large coherent subjects or prove real-photography accuracy. No model training.', 'summary':summary,'conflicts':conflicts,'valid_controls':allowed}
    (ROOT/'qa/v044-motion-benchmark.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n');print(json.dumps(summary,indent=2))
    assert summary['previous_false_accepts']==12 and summary['new_false_accepts']==0
    assert summary['max_valid_error_px']<.5
    assert all(r.get('change_from_previous_px',0)<1e-9 for r in allowed)

if __name__=='__main__':run()
