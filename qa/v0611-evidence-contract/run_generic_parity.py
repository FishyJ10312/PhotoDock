"""Exercise the reusable caller with frozen historical evidence; no QA imports in it."""
from pathlib import Path
import json,hashlib,sys,time,resource
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(W));sys.path.insert(0,str(W/'research'))
import cv2,numpy as np
from imaging import warp_exclusion_mask
from evidence_review import run_review
cv2.setNumThreads(1);key=sys.argv[1];C=W/'qa/v0607-cohort-continuity';O=W/'qa/v0608-region-cohorts';P=W/'qa/v0609-surface-consensus';T=W/'qa/v0610-instance-ownership'
dest=Q/'generic-parity'/key;dest.mkdir(parents=True,exist_ok=False);inputs=dest/'inputs';inputs.mkdir()
def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()
def descriptor(p):return {'path':str(p),'sha256':sha(p)}
meta=json.loads((C/'cache'/key/'meta.json').read_text());x,y,r,b=meta['box']
before=np.load(O/'plans-coverage-pinned'/key/'eligible.npy',mmap_mode='r')
np.save(inputs/'selected.npy',~before)
protect=np.array(np.load(O/'plans-local'/key/'protected.npy',mmap_mode='r'))
for i in range(len(before)):
    info=json.loads((C/'model-inputs'/key/f'{i:02d}.json').read_text());h,w=info['shape'];markers=np.zeros((h,w),bool)
    for point,label in zip(info['points'],info['labels']):
        if label==0:markers[point[1]+info['crop'][1],point[0]+info['crop'][0]]=True
    matrix=meta['recipe']['transforms'][i];matrix=None if matrix is None else np.asarray(matrix,float)
    protect[i]|=warp_exclusion_mask(markers,matrix,(h,w))[y:b,x:r]
np.save(inputs/'protected.npy',protect)
paths={'rgb':O/'plans-local'/key/'rgb.npy','selected':inputs/'selected.npy','protected':inputs/'protected.npy',
    'semantic':P/'semantic-motion'/key/'semantic.npy','proposals':P/'semantic-visibility-candidate'/key/'semantic-extra.npy',
    'initial_eligible':P/'temporal-return-fast-candidate'/key/'eligible.npy',
    'background_visible':P/'novelty'/key/'witness.npy','novelty':P/'novelty'/key/'third-distance.npy'}
ids=meta['params']['ids']
request={'version':1,'selection':{'ids':ids,'reference_id':ids[0]},
    'sources':[{'id':aid,'sha256':row['sha256']} for aid,row in zip(ids,meta['sources'])],
    'geometry':{'canvas_shape':[h,w],'roi':meta['box'],
        'binding_sha256':hashlib.sha256(json.dumps(meta['recipe'],sort_keys=True,separators=(',',':')).encode()).hexdigest()},
    'selection_state':'research-unconfirmed','arrays':{k:descriptor(p) for k,p in paths.items()},
    'flow_pairs':[descriptor(C/'deform-vectors'/key/f'{i:02d}-{i+1:02d}.npz') for i in range(23)]}
(dest/'frozen-request.json').write_text(json.dumps(request,indent=2)+'\n')
start=time.monotonic()
result=run_review(request,dest/'workspace',progress=lambda phase,index:print(key,phase,index,flush=True))
first_seconds=time.monotonic()-start;resultdir=Path(result['report_path']).parent
current=np.load(resultdir/'eligible.npy',mmap_mode='r');expected=np.load(T/'whole-instance-candidate'/key/'eligible.npy',mmap_mode='r')
equal=np.array_equal(current,expected)
prior=np.load(paths['initial_eligible'],mmap_mode='r');extra=np.load(resultdir/'extra.npy',mmap_mode='r')
assert equal and np.array_equal(extra,prior&~current)
stored={str(p.relative_to(dest)):sha(p) for p in (dest/'workspace').rglob('*') if p.is_file()}
start=time.monotonic();repeat=run_review(request,dest/'workspace');repeat_seconds=time.monotonic()-start
assert repeat['cached'] and stored=={str(p.relative_to(dest)):sha(p) for p in (dest/'workspace').rglob('*') if p.is_file()}
report={'scene':key,'exact_same_original_all24_scope':True,'reference':0,'eligible_bit_exact_QA0610':equal,
    'delta_definition_matches_initial_minus_output':True,'repeat_cached_no_file_changes':True,
    'minimum_sources':int(current.sum(0).min()),'protected_background_unchanged_from_baseline':not bool((prior&~current&protect).any()),
    'seconds':first_seconds,'repeat_seconds':repeat_seconds,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,
    'real_RGB_quality_not_improved_by_refactor':True,'production_activation':False,'result':result}
(dest/'parity.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
