"""Stage-one fixed red cases; all source neighbours fixed before predictions."""
from pathlib import Path
import sys,json,time,hashlib,resource
import cv2,numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1];old=W/'qa/v0621-thin-structures';cv2.setNumThreads(1)
from observe_pairs import observe
from background_evidence import classify_stack,completion_only
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('Offline public evidence')
    if event=='open' and isinstance(args[0],(str,bytes)) and any(x in str(args[0]) for x in ['evaluation-only','training-inputs','soba-annotation-metadata/test.json']):raise RuntimeError('Future evaluation labels are not inference inputs')
sys.addaudithook(guard)
seq,mode=sys.argv[1:];assert mode in ['structure','shadow'];assert seq in ['bike-packing','soba-7722331','scooter-black','blackswan']
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest();stage=json.loads((Q/'staged-rules-before-predictions.json').read_text())
targets=stage['stage1_fixed_red_targets'][seq];n=21 if seq=='soba-7722331' else 12 if seq=='blackswan' else 24
water=None
if seq=='blackswan':water=next(s for s in json.loads((W/'qa/v0553-p0-dataset/inference-plan.json').read_text())['scenes'] if s['id']=='blackswan')
def paths(i):
    if seq=='bike-packing':return W/'qa/v0611-evidence-contract/external-evaluation/bike-packing/frames'/f'{i:05d}.jpg',W/'qa/v0611-evidence-contract/memory-observation/bike-packing'/f'{i:05d}.png'
    if seq=='scooter-black':return W/'qa/v0620-component-validation/holdout-sources/davis/frames'/f'{i:05d}.jpg',W/'qa/v0620-component-validation/holdout-forward'/f'{i:05d}.png'
    if seq=='blackswan':return Path(water['frames'][i]['path']),W/'qa/v0553-p0-dataset/predictions/candidate/blackswan'/f'{i:02d}.npz'
    return old/'sources/soba-7722331/frames'/f'{i:05d}.jpg',old/'sources/soba-7722331/derived/object-inputs'/f'{i:05d}.png'
inputs=[{'frame':i,'RGB':str(paths(i)[0]),'RGB_SHA256':sha(paths(i)[0]),'object':str(paths(i)[1]),'object_SHA256':sha(paths(i)[1])} for i in range(n)]
def load(i):
    p,m=paths(i);assert sha(p)==inputs[i]['RGB_SHA256'] and sha(m)==inputs[i]['object_SHA256']
    return np.asarray(Image.open(p).convert('RGB')),(np.load(m)['masks'].any(0) if m.suffix=='.npz' else np.asarray(Image.open(m))>0)
out=Q/'predictions-mixed-cohort'/mode/seq;out.mkdir(parents=True,exist_ok=False)
(out/'before-predictions.json').write_text(json.dumps({'inputs':inputs,'targets':targets,'neighbours':{str(i):sorted([j for j in range(n) if j!=i],key=lambda j:(abs(i-j),j))[:6] for i in targets},
    'source30_not_independent_again':True,'helper_SHA256':sha(Q/'background_evidence.py'),'observer_SHA256':sha(Q/'observe_pairs.py'),
    'no_GT_or_new_model_inference_or_training':True,'no_final_RGB_or_clean_source_admission':True},indent=2)+'\n')
start=time.monotonic();records=[]
for i in targets:
    rgb,obj=load(i);h,w=obj.shape
    proposal_path=(old/'predictions/native-temporal-provenance'/seq/f'{i:05d}.png') if mode=='structure' else (old/'predictions/shadow-fixed/soba-7722331'/f'{i:05d}.png') if seq=='soba-7722331' else old/'predictions/shadow-fixed/protection'/f'{seq}-{i:05d}.png'
    proposal=np.asarray(Image.open(proposal_path))>0
    refs=[];valid=[];fg=[];moving=[];exposure=[];reports=[];neighbours=sorted([j for j in range(n) if j!=i],key=lambda j:(abs(i-j),j))[:6]
    for j in neighbours:
        source,source_object=load(j)
        try:
            r,v,f,m,e,report=observe(rgb,source,obj,source_object,proposal)
            refs.append(r);valid.append(v);fg.append(f);moving.append(m);exposure.append(e);reports.append({'source':j,'status':'measured',**report})
            print(seq,i,'source',j,'static',int(v.sum()),'moving',int(m.sum()),'exposure',e,flush=True)
        except ValueError as error:
            reports.append({'source':j,'status':'rejected','reason':str(error)});print(seq,i,'source',j,'REJECT',str(error),flush=True)
    evidence={k:np.zeros((h,w),bool if k in ['shadow','static_dark','dynamic_or_unknown'] else np.uint8) for k in ['shadow','static_dark','static_texture_views','clear_views','foreground_motion_views','dynamic_or_unknown']}
    if refs:
        refs=np.stack(refs);valid=np.stack(valid);fg=np.stack(fg);moving=np.stack(moving)
        # A halo prevents classification tile boundaries becoming new selection seams.
        for top in range(0,h,128):
            end=min(h,top+128);a=max(0,top-6);b=min(h,end+6)
            r=classify_stack(rgb[a:b],refs[:,a:b],valid[:,a:b],fg[:,a:b],moving[:,a:b],exposure_ok=exposure)
            for key in evidence:evidence[key][top:end]=r[key][top-a:end-a]
    if mode=='structure':result,report=completion_only(obj,proposal,evidence)
    else:
        raw=evidence['shadow']&~obj;vicinity=cv2.dilate((obj|proposal).astype(np.uint8),cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(11,11)))>0
        count,labels,stats,_=cv2.connectedComponentsWithStats(raw.astype(np.uint8),8);result=np.zeros_like(raw)
        for key in np.unique(labels[vicinity]):
            if key and stats[key,4]>=16:result |= labels==key
        if result.mean()>.1:result[:]=False;report={'rejected':'existing10percent_area_limit'}
        else:report={'physically_supported_shadow_pixels':int(result.sum()),'neural_prior_not_required_for_every_pixel':True,'output_not_dilated':True}
    p=out/f'{i:05d}.png';Image.fromarray(result.astype(np.uint8)*255).save(p)
    ep=out/f'{i:05d}-evidence.npz';np.savez_compressed(ep,**evidence)
    rec={'index':i,'prediction_SHA256':sha(p),'evidence_SHA256':sha(ep),'reports':reports,'result':report,'proposal_SHA256':sha(proposal_path)};records.append(rec)
    (out/f'{i:05d}-observations.json').write_text(json.dumps(rec,indent=2)+'\n');print('DONE',seq,i,int(result.sum()),flush=True)
(out/'frozen-predictions.json').write_text(json.dumps({'sequence':seq,'mode':mode,'predictions':records,'all_stage1_predictions_frozen_before_evaluation':True,
    'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,
    'helper_SHA256':sha(Q/'background_evidence.py'),'observer_SHA256':sha(Q/'observe_pairs.py'),'no_final_RGB_or_private_inputs_or_training':True},indent=2)+'\n')
