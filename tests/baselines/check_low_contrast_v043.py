"""Seeded generated fixtures; no photographs, training, or PS comparison."""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(Path(__file__).resolve().parent))
import cv2
import numpy as np
from reproduce_long_v04 import scene, endpoint_error
from alignment_baseline_v042 import estimate_alignment as previous
from stacking import estimate_alignment as current


def faint(seed, contrast=.15):
    return np.rint(120 + (scene(seed).astype(np.float32)-120)*contrast).astype(np.uint8)


def pair(seed, contrast=.15, occlusion=False):
    a = faint(seed, contrast)
    h, w = a.shape[:2]
    transform = cv2.getRotationMatrix2D((w/2,h/2),.7,1)
    transform[:,2] += [3.3,-2.4]
    b = cv2.warpAffine(a,transform,(w,h),borderMode=cv2.BORDER_REFLECT)
    rng = np.random.default_rng(seed+10)
    b = np.clip(np.rint(b.astype(float)+rng.normal(0,.45,b.shape)),0,255).astype(np.uint8)
    roi = None
    if occlusion:
        # Explicit user exclusion covers both positions of independent foreground.
        patch = rng.integers(0,256,(180,230,3),dtype=np.uint8)
        a[130:310,190:420] = patch
        b[139:319,174:404] = patch
        roi = [.25,.23,.70,.70]
    return a,b,cv2.invertAffineTransform(transform),roi


def negatives():
    flat = np.full((480,640,3),120,np.uint8)
    rng = np.random.default_rng(3901)
    local = flat.copy(); local[200:280,280:360] = faint(3907)[200:280,280:360]
    yield 'flat',flat,flat,None
    yield 'local-cluster',local,local,None
    yield 'unrelated-faint',faint(3911),faint(3917),None
    yield 'independent-noise',np.clip(flat+rng.normal(0,2,flat.shape),0,255).astype('uint8'),np.clip(flat+rng.normal(0,2,flat.shape),0,255).astype('uint8'),None
    yield 'whole-image-excluded',faint(3923),faint(3923),[0,0,1,1]
    a=faint(3929)
    yield 'large-displacement',a,cv2.warpAffine(a,np.float32([[1,0,150],[0,1,0]]),(640,480)),None


def run():
    rows=[]
    # Seeds never used during threshold selection; 24 independent positive pairs.
    for seed in (3501,3511,3527,3541):
        for contrast in (.1,.15,.2):
            for occlusion in (False,True):
                a,b,truth,roi=pair(seed,contrast,occlusion)
                row={'seed':seed,'contrast':contrast,'excluded_foreground':occlusion}
                for label,fn in [('v042',previous),('v043',current)]:
                    start=time.monotonic()
                    try:
                        mat,report=fn(a,b,roi)
                        row[label]={'error_px':endpoint_error(mat,truth,a.shape),'diagnostics':report}
                    except ValueError as e: row[label]={'rejected':str(e)}
                    row[label]['seconds']=time.monotonic()-start
                rows.append(row)
    rejected=[]
    for name,a,b,roi in negatives():
        try: current(a,b,roi); rejected.append({'case':name,'rejected':False})
        except ValueError as e: rejected.append({'case':name,'rejected':True,'reason':str(e)})
    summary={}
    for label in ('v042','v043'):
        errors=[r[label]['error_px'] for r in rows if 'error_px' in r[label]]
        summary[label]={'accepted':len(errors),'total':len(rows),'max_error_px':max(errors) if errors else None,
                        'median_error_px':float(np.median(errors)) if errors else None,
                        'median_seconds':float(np.median([r[label]['seconds'] for r in rows]))}
    result={'scope':'Generated low-contrast known-transform fixtures only; excludes real-photography accuracy and model training.',
            'summary':summary,'cases':rows,'negative_controls':rejected}
    (ROOT/'qa/v043-alignment-benchmark.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps({'summary':summary,'negative_controls':rejected},indent=2,ensure_ascii=False))
    assert summary['v043']['accepted']>=20
    assert summary['v043']['max_error_px']<.5
    assert all(r['rejected'] for r in rejected)

if __name__=='__main__':run()
