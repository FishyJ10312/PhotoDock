"""New textures, source geometry and object holes after method freeze."""
from pathlib import Path
import json,hashlib,time,resource
import numpy as np
from PIL import Image
from overlap_surfaces import plan,linear,codes,BudgetExceeded
Q=Path(__file__).resolve().parent;protocol=json.loads((Q/'independent-protocol-final-before-images.json').read_text())
assert hashlib.sha256((Q/'overlap_surfaces.py').read_bytes()).hexdigest()==protocol['algorithm_source_sha256']
dest=Q/'generated-independent';dest.mkdir(exist_ok=False);reports=[]
for seed in protocol['heldout_generated_seeds']:
    start=time.monotonic();rng=np.random.default_rng(seed)
    h,w,n=(48,96,9) if seed==641901 else (64,80,6)
    rgb=rng.integers(40,180,(h,w,3),dtype=np.uint8);pixels=np.stack([linear(rgb)]*n)
    visible=np.zeros((n,h,w),bool)
    if n==9:visible[:3,:,:48]=True;visible[3:6,:,24:72]=True;visible[6:,:,48:]=True
    else:
        visible[:3,:40]=True;visible[3:,24:]=True
        for i in range(n):pixels[i]=linear(rgb.astype(np.float32)+[-.3,0,.3][i%3])
    domain=np.zeros((h,w),bool);domain[6:h-6,5:w-5]=True
    if n==6:domain[20:35,20:30]=False;domain[40:50,50:60]=False
    # Actual occluder/shadow colours exist at missing observations. An invalid
    # source entering the sampler can no longer pass by coincidental BG RGB.
    for i in range(n):pixels[i,~visible[i]]=linear(rng.integers(1,30,(int((~visible[i]).sum()),3),dtype=np.uint8))
    baseline=linear(rgb);baseline[domain]=linear(rgb[domain].astype(np.float32)+14)
    originals=[a.copy() for a in (pixels,visible,domain,baseline)]
    result=plan(pixels,visible,domain,baseline,max_seconds=20)
    passed=result['accepted'] and float(np.max(np.abs(codes(result['output'])-rgb)))<.02
    if result['accepted']:
        assert not (result['donors']&~visible).any()
        expected=np.where(result['donors'][...,None],pixels,0).sum(0)/np.maximum(result['donors'].sum(0,dtype=np.int16),1)[...,None]
        assert np.array_equal(expected[domain],result['output'][domain])
    for a,b in zip(originals,(pixels,visible,domain,baseline)):assert np.array_equal(a,b)
    Image.fromarray(np.clip(np.rint(codes(result['output'])),0,255).astype(np.uint8)).save(dest/f'{seed}.png')
    reports.append({'seed':seed,'accepted':result['accepted'],'passed_frozen_expected_truth':bool(passed),'reason':result['reason'],
        'source_minimum':result.get('minimum_sources'),'maximum_join_codes':result.get('maximum_join_codes'),
        'same_model_code_sha256':protocol['algorithm_source_sha256'],'seconds':time.monotonic()-start,
        'no_inputs_changed':True,'not_a_real_scene_or_detection_test':True})
(dest/'first-results.json').write_text(json.dumps(reports,indent=2)+'\n');print(json.dumps(reports,indent=2),flush=True)
assert all(r['passed_frozen_expected_truth'] for r in reports),'Independent generated tests failed; preserve first result'
