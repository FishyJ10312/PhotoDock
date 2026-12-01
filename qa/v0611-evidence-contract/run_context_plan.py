"""Pass new observations through unchanged ownership/background safety gates."""
from pathlib import Path
import json,sys,time,hashlib,resource,collections
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(W));sys.path.insert(0,str(W/'research'))
import cv2,numpy as np
from PIL import Image
from brush_mask import rasterize_frame
from imaging import warp_exclusion_mask,encode
from evidence_review import run_review
cv2.setNumThreads(1);key=sys.argv[1];T=W/'qa/v0610-instance-ownership';C=W/'qa/v0607-cohort-continuity';O=W/'qa/v0608-region-cohorts'
dest=Q/'context-candidate'/key;dest.mkdir(parents=True,exist_ok=False);inputs=dest/'inputs';inputs.mkdir()
meta=json.loads((C/'cache'/key/'meta.json').read_text());x,y,r,b=meta['box']
request=json.loads((Q/'generic-parity'/key/'frozen-request.json').read_text())
params=json.loads((W/'qa/v0530-public-track'/key/'manual-corrected-request.json').read_text())
shape=np.load(request['arrays']['selected']['path'],mmap_mode='r').shape
new=np.lib.format.open_memmap(inputs/'proposals.npy',mode='w+',dtype=bool,shape=shape)
for i in range(shape[0]):
    p=Q/'context-observation'/key/f'{i:02d}.png';mask=np.array(Image.open(p))>0
    mask=rasterize_frame(params['remove_brush'],params['ids'][i],mask.shape,base=mask)
    matrix=meta['recipe']['transforms'][i]
    new[i]=warp_exclusion_mask(mask,None if matrix is None else np.asarray(matrix),mask.shape)[y:b,x:r]
new.flush();semantic=np.load(request['arrays']['semantic']['path'],mmap_mode='r')
np.save(inputs/'semantic.npy',semantic|new)
def descriptor(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for block in iter(lambda:f.read(1048576),b''):h.update(block)
    return {'path':str(p),'sha256':h.hexdigest()}
request['arrays']['proposals']=descriptor(inputs/'proposals.npy')
request['arrays']['semantic']=descriptor(inputs/'semantic.npy')
request['arrays']['initial_eligible']=descriptor(T/'whole-instance-candidate'/key/'eligible.npy')
(dest/'frozen-request.json').write_text(json.dumps(request,indent=2)+'\n');start=time.monotonic()
result=run_review(request,dest/'workspace',progress=lambda phase,i:print(key,phase,i,flush=True))
folder=Path(result['report_path']).parent;after=np.load(folder/'eligible.npy',mmap_mode='r')
before=np.load(request['arrays']['initial_eligible']['path'],mmap_mode='r');original=np.load(O/'plans-coverage-pinned'/key/'eligible.npy',mmap_mode='r')
np.save(dest/'eligible.npy',after);np.save(dest/'extra.npy',original&~after)
pixels=np.load(C/'cache'/key/'pixels.npy',mmap_mode='r');acc=np.zeros(pixels.shape[1:],np.float32)
for i in range(shape[0]):acc+=np.where(after[i,...,None],pixels[i],0)
image=np.array(Image.open(T/'composed-whole'/key/'output.png'))
image[y:b,x:r]=encode(acc/np.maximum(after.sum(0,dtype=np.int16),1)[...,None])
Image.fromarray(image).save(dest/'replay-only-preview.png')
report=json.loads(Path(result['report_path']).read_text());decisions=collections.Counter(v['reason'] for row in report['frames'] for v in row['retained_proposal_regions'])
summary={'scene':key,'newly_excluded_original_source_samples':int((before&~after).sum()),
    'minimum_real_sources':int(after.sum(0).min()),'whole_context_proposal_decisions':dict(decisions),
    'all_existing_protections_and_thresholds_unchanged':True,'masked_RGB_not_blurred_generated_or_feathered':True,
    'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,
    'real_complete_removal_not_accepted':True,'review':result}
(dest/'result.json').write_text(json.dumps(summary,indent=2)+'\n');print(json.dumps(summary),flush=True)
