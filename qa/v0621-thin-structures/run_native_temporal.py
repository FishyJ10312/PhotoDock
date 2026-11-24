"""Streaming two-sided native labels, fixed semantic masks, no later GT."""
from pathlib import Path
import sys,json,time,hashlib,resource
import cv2,numpy as np
from PIL import Image
from native_temporal import warp_state,reseed,fuse,reverse_observation
Q=Path(__file__).resolve().parent;W=Q.parents[1];cv2.setNumThreads(1)
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('Offline public case')
    if event=='open' and isinstance(args[0],(str,bytes)) and 'evaluation-only-labels' in str(args[0]):raise RuntimeError('Future labels are not inputs')
sys.addaudithook(guard)
seq=sys.argv[1];assert seq in ['stroller','bike-packing','motorbike','scooter-black']
if seq in ['stroller','bike-packing']:
    root=W/'qa/v0611-evidence-contract/external-evaluation'/seq;base=W/'qa/v0611-evidence-contract/memory-observation'/seq
elif seq=='scooter-black':root=W/'qa/v0620-component-validation/holdout-sources/davis';base=W/'qa/v0620-component-validation/holdout-forward'
else:root=Q/'sources'/seq;base=Q/'predictions/union'/seq
variant=sys.argv[2] if len(sys.argv)>2 else 'feedback-first'
assert variant in ['feedback-first','reverse-observation','rgb-observation','provenance']
mode={'feedback-first':'native-temporal','reverse-observation':'native-temporal-observed','rgb-observation':'native-temporal-rgb','provenance':'native-temporal-provenance'}[variant]
out=Q/'predictions'/mode/seq;out.mkdir(parents=True,exist_ok=False)
for d in ['forward','reverse']:(out/d).mkdir()
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest();frozen=json.loads((base/'frozen-predictions.json').read_text())
inputs=[{'index':i,'RGB_SHA256':sha(root/'frames'/f'{i:05d}.jpg'),'mask_SHA256':sha(base/f'{i:05d}.png')} for i in range(24)]
(out/'protocol-before-predictions.json').write_text(json.dumps({'method':'two-sided native FG/BG/unknown with fixed semantic interiors',
 'source_SHA256':sha(Q/'native_temporal.py'),'input_rows':inputs,'first_selection_identical':True,
 'newly_seeded_semantic_interiors_are_proposals_not_true_background':True,'no_GT_or_RGB_changes':True,'reverse_endpoint':variant,
 'parameters':{'cycle_native':.5,'brightness_codes':28,'boundary_side':12,'foreground_interior_distance':4}},indent=2)+'\n')
start=time.monotonic()
def load(i):
    image=root/'frames'/f'{i:05d}.jpg';p=base/f'{i:05d}.png'
    assert sha(image)==inputs[i]['RGB_SHA256'] and sha(p)==frozen['predictions'][i]['prediction_sha256']
    return np.asarray(Image.open(image).convert('RGB')),np.asarray(Image.open(p))>0
previous,mask=load(0);state=np.where(mask,2,1).astype('uint8')
Image.fromarray(state).save(out/'forward/00000.png');reports=[]
if variant in ['feedback-first','rgb-observation','provenance']:
    for i in range(1,24):
        current,mask=load(i);observed,report=warp_state(previous,current,state);state=reseed(observed,mask)
        Image.fromarray(state).save(out/'forward'/f'{i:05d}.png');previous=current;reports.append({'direction':'forward','frame':i,**report});print(seq,'forward',i,report['known_native_pixels'],flush=True)
else:
    origin=Q/'predictions/native-temporal'/seq
    for i in range(1,24):
        p=origin/'forward'/f'{i:05d}.png';target=out/'forward'/f'{i:05d}.png';target.write_bytes(p.read_bytes())
        reports.append({'direction':'forward-reused','frame':i,'SHA256':sha(p)})
    previous,mask=load(23);state=reverse_observation(mask)
if variant in ['rgb-observation','provenance']:state=reverse_observation(mask)
Image.fromarray(state).save(out/'reverse/00023.png')
for i in range(22,-1,-1):
    current,mask=load(i);observed,report=warp_state(previous,current,state);state=reseed(observed,mask)
    Image.fromarray(state).save(out/'reverse'/f'{i:05d}.png');previous=current;reports.append({'direction':'reverse','frame':i,**report});print(seq,'reverse',i,report['known_native_pixels'],flush=True)
records=[]
for i in range(24):
    _,mask=load(i);forward=np.asarray(Image.open(out/'forward'/f'{i:05d}.png'));reverse=np.asarray(Image.open(out/'reverse'/f'{i:05d}.png'))
    result,report=(mask.copy(),{'initial_mask_unchanged':True}) if i==0 else fuse(mask,forward,reverse)
    p=out/f'{i:05d}.png';Image.fromarray(result.astype('uint8')*255).save(p);records.append({'index':i,'prediction_sha256':sha(p),'report':report})
(out/'frozen-predictions.json').write_text(json.dumps({'sequence':seq,'predictions':records,'frozen_before_evaluation':True,'source_SHA256':sha(Q/'native_temporal.py'),
 'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,'flow_reports':reports,
 'no_new_model_inference_or_training_or_RGB_changes':True,'review_required':True,'reverse_endpoint':variant},indent=2)+'\n')
