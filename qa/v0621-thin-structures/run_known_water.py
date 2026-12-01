"""Known water regression, fixed source order and baseline masks; no later GT."""
from pathlib import Path
import sys,json,hashlib,time,resource
import cv2,numpy as np
from PIL import Image
from native_temporal import warp_state,reseed,fuse,reverse_observation
Q=Path(__file__).resolve().parent;W=Q.parents[1];old=W/'qa/v0553-p0-dataset';cv2.setNumThreads(1)
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('Offline protection regression')
    if event=='open' and isinstance(args[0],(str,bytes)) and any(x in str(args[0]) for x in ['annotations','groundtruth','evaluation-only']):raise RuntimeError('Later GT not an input')
sys.addaudithook(guard)
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
scene=next(x for x in json.loads((old/'inference-plan.json').read_text())['scenes'] if x['id']=='blackswan')
out=Q/'predictions/native-temporal-provenance/blackswan';out.mkdir(parents=True,exist_ok=False)
for d in ['forward','reverse']:(out/d).mkdir()
inputs=[{'frame':i,'RGB':r['path'],'RGB_SHA256':r['sha256'],
    'mask_path':str(old/'predictions/candidate/blackswan'/f'{i:02d}.npz'),
    'mask_SHA256':sha(old/'predictions/candidate/blackswan'/f'{i:02d}.npz')} for i,r in enumerate(scene['frames'])]
(out/'before-predictions.json').write_text(json.dumps({'source':'known blackswan12, not independent holdout','inputs':inputs,
    'helper_SHA256':sha(Q/'native_temporal.py'),'no_changes_to_RGB':True,'baseline_seed_identical':True,
    'water_trail_final_RGB_not_certified_by_mask_regression':True},indent=2)+'\n')
def load(i):
    row=inputs[i];ip=Path(row['RGB']);mp=Path(row['mask_path']);assert sha(ip)==row['RGB_SHA256'] and sha(mp)==row['mask_SHA256']
    return np.asarray(Image.open(ip).convert('RGB')),np.load(mp)['masks'].any(axis=0)
start=time.monotonic();n=len(inputs);previous,mask=load(0);state=np.where(mask,2,1).astype(np.uint8)
Image.fromarray(state).save(out/'forward/00000.png')
for i in range(1,n):
    current,mask=load(i);observed,_=warp_state(previous,current,state);state=reseed(observed,mask)
    Image.fromarray(state).save(out/'forward'/f'{i:05d}.png');previous=current;print('forward',i,flush=True)
state=reverse_observation(mask);Image.fromarray(state).save(out/'reverse'/f'{n-1:05d}.png')
for i in range(n-2,-1,-1):
    current,mask=load(i);observed,_=warp_state(previous,current,state);state=reseed(observed,mask)
    Image.fromarray(state).save(out/'reverse'/f'{i:05d}.png');previous=current;print('reverse',i,flush=True)
records=[]
for i in range(n):
    _,mask=load(i);a=np.asarray(Image.open(out/'forward'/f'{i:05d}.png'));b=np.asarray(Image.open(out/'reverse'/f'{i:05d}.png'))
    result,report=(mask.copy(),{'seed_unchanged':True}) if i==0 else fuse(mask,a,b)
    p=out/f'{i:05d}.png';Image.fromarray(result.astype(np.uint8)*255).save(p)
    records.append({'index':i,'prediction_sha256':sha(p),'report':report})
(out/'frozen-predictions.json').write_text(json.dumps({'sequence':'blackswan','predictions':records,'frozen_before_evaluation':True,
    'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,
    'helper_SHA256':sha(Q/'native_temporal.py'),'no_new_model_inference_training_or_RGB_changes':True},indent=2)+'\n')
