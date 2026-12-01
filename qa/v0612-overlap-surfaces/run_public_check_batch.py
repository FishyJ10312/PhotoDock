"""One frozen annotated real sampler check; no held-out reference read."""
from pathlib import Path
import json,hashlib,time,resource
import numpy as np
from PIL import Image
from overlap_surfaces_batch import plan,linear,codes,BudgetExceeded
Q=Path(__file__).resolve().parent;protocol=json.loads((Q/'known-performance-protocol-before-rerun.json').read_text())
assert hashlib.sha256((Q/'overlap_surfaces_batch.py').read_bytes()).hexdigest()==protocol['algorithm_source_sha256']
root=Q/'public-independent';manifest=json.loads((root/'manifest.json').read_text());dest=Q/'public-batch-result';dest.mkdir(exist_ok=False)
expected={str((Q/v['path']).resolve()):v['sha256'] for v in manifest['records'] if v['role']=='inputs'}
def checked(path):
    assert hashlib.sha256(path.read_bytes()).hexdigest()==expected[str(path.resolve())]
    return np.array(Image.open(path))
start=time.monotonic();rgb=np.stack([checked(root/'inputs/input'/f'{i:02d}.jpg') for i in range(24)])
labels=np.stack([checked(root/'inputs/groundtruth'/f'{i:02d}.png') for i in range(24)])
assert labels.shape==rgb.shape[:3]
visible=labels==0;domain=np.any(np.isin(labels,[50,170,255]),axis=0)&np.all(labels!=85,axis=0)
pixels=linear(rgb);baseline=pixels.mean(0,dtype=np.float32)
try:result=plan(pixels,visible,domain,baseline,max_seconds=20)
except BudgetExceeded as error:result={'accepted':False,'reason':'cooperative_resource_budget_exhausted','phase':error.phase,'output':baseline,'donors':None}
out=np.clip(np.rint(codes(result['output'])),0,255).astype(np.uint8);Image.fromarray(out).save(dest/'output.png')
Image.fromarray(np.clip(np.rint(codes(baseline)),0,255).astype(np.uint8)).save(dest/'before.png')
np.save(dest/'domain.npy',domain)
if result['accepted']:np.save(dest/'donors.npy',result['donors'])
record={k:v for k,v in result.items() if k not in ('output','donors','nodes','proposed_output')}
record.update(sequence='CDNet shadow/bungalows',width=rgb.shape[2],height=rgb.shape[1],native_frames=24,
    foreground_and_shadow_visibility_from_official_labels=True,not_end_to_end_detection_or_shadow_cleanup=True,
    heldout_references_read=False,first_result_frozen_before_reference_evaluation=False,
    known_validation_after_first_result=True,not_a_second_blind_test=True,
    code_sha256=protocol['algorithm_source_sha256'],seconds=time.monotonic()-start,
    peak_MiB=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,
    requested_moving_or_shadow_pixels=int(domain.sum()),input_shadow_samples=int((labels==50).sum()),
    output_sha256=hashlib.sha256((dest/'output.png').read_bytes()).hexdigest())
(dest/'frozen-result.json').write_text(json.dumps(record,indent=2)+'\n');print(json.dumps({k:v for k,v in record.items() if k!='records'},indent=2),flush=True)
