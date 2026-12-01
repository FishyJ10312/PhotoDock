"""Same first-frame union, separate bounded part memories, native output."""
from pathlib import Path
import sys,json,hashlib,time,resource,gc
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path[:0]=[str(Q),str(W),str(W/'qa')];sys.dont_write_bytecode=True
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('Offline fixed checkpoint')
    if event=='open' and isinstance(args[0],(str,bytes)) and 'evaluation-only' in str(args[0]):raise RuntimeError('Later GT is not an inference input')
sys.addaudithook(guard)
import numpy as np
from PIL import Image
import torch
torch.set_num_threads(2);torch.set_num_interop_threads(1)
from sam2.build_sam import build_sam2_video_predictor
import sam2.sam2_video_predictor as video
from lazy_sam_frames_v0522 import FrozenCropFrames
seq=sys.argv[1];assert seq in ['stroller','bike-packing','motorbike','scooter-black','blackswan']
old=W/'qa/v0611-evidence-contract';prior=W/'qa/v0620-component-validation'
if seq in ['stroller','bike-packing']:
    base=old/'memory-observation'/seq;container=base/'decoded-original-pixels';seedpath=base/'00000.png';count=24
elif seq=='scooter-black':
    base=prior/'holdout-forward';container=base/'lossless-RGB';seedpath=base/'00000.png';count=24
else:
    base=Q/'sources'/seq;container=base/'lossless-RGB';seedpath=base/'selection-input/00000.png';count=len(list(container.glob('*.png')))
out=Q/'predictions/part-memory'/seq;out.mkdir(parents=True,exist_ok=False);sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
raw=np.asarray(Image.open(seedpath));seed=(raw>0)&(raw<255) if raw.max() not in (1,255) else raw>0
partition=json.loads((Q/'seed-inputs'/seq/'manifest.json').read_text());assert sha(seedpath)==partition['seed_SHA256']
parts=[]
for rec in partition['rows']:
    p=Path(rec['path']);assert sha(p)==rec['SHA256'];parts.append(np.asarray(Image.open(p))>0)
assert np.array_equal(np.stack(parts).sum(0),seed.astype(np.int64))
report=partition['report'];h,w=seed.shape
rows=[{'path':str(container/f'{i:05d}.png'),'sha256':sha(container/f'{i:05d}.png')} for i in range(count)]
checkpoint=W/'qa/sam2-runtime-v0448/sam2.1_hiera_tiny.pt';assert sha(checkpoint)=='7402e0d864fa82708a20fbd15bc84245c2f26dff0eb43a4b5b93452deb34be69'
(out/'protocol-before-predictions.json').write_text(json.dumps({'method':'part memories from same union seed, fixed full-native source context',
 'seed_parts':report,'source_SHA256':sha(Path(__file__)),'partition_SHA256':sha(Q/'seed_parts.py'),
 'first_seed_SHA256':sha(seedpath),'source_native_wh':[w,h],'threshold':0,'postprocessing':False,
 'only_first_union_used_no_official_instance_IDs':True,'rows':rows},indent=2)+'\n')
start=time.monotonic()
if len(parts)==1 and (base/'frozen-predictions.json').exists():
    original=json.loads((base/'frozen-predictions.json').read_text());records=[]
    for rec in original['predictions']:
        i=rec['index'];source=base/f'{i:05d}.png';assert sha(source)==rec['prediction_sha256']
        p=out/f'{i:05d}.png';p.write_bytes(source.read_bytes());records.append({'index':i,'prediction_sha256':sha(p)})
    (out/'frozen-predictions.json').write_text(json.dumps({'sequence':seq,'predictions':records,'seed_parts':report,'frozen_before_evaluation':True,
      'reused_same_input_same_model_baseline_no_new_information':True,'model_inference_calls':0,'seconds':time.monotonic()-start,
      'source_SHA256':sha(Path(__file__)),'partition_SHA256':sha(Q/'seed_parts.py'),'no_later_labels_or_RGB_changes_or_training':True},indent=2)+'\n')
    print(seq,'single seed core, baseline preserved without repeating model',flush=True)
    raise SystemExit(0)
model=build_sam2_video_predictor('configs/sam2.1/sam2.1_hiera_t.yaml',str(checkpoint),device='cpu',mode='eval',apply_postprocessing=False,vos_optimized=False)
frames=FrozenCropFrames(rows,[0,0,w,h])
def loader(video_path,image_size,offload_video_to_cpu,async_loading_frames,compute_device,**kwargs):return frames,h,w
video.load_video_frames=loader;records=[]
with torch.inference_mode():
    state=model.init_state(seq,offload_video_to_cpu=True,offload_state_to_cpu=True,async_loading_frames=False)
    for i,part in enumerate(parts):model.add_new_mask(state,frame_idx=0,obj_id=i+1,mask=part)
    for i,ids,logits in model.propagate_in_video(state,start_frame_idx=0,max_frame_num_to_track=count,reverse=False):
        assert ids==list(range(1,len(parts)+1))
        result=seed if i==0 else (logits[:,0]>0).any(dim=0).cpu().numpy()
        p=out/f'{i:05d}.png';Image.fromarray(result.astype(np.uint8)*255).save(p)
        records.append({'index':i,'prediction_sha256':sha(p)})
        peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576
        print(seq,'part-memory',i,int(result.sum()),'peakMiB',round(peak,1),flush=True)
        if peak>3072:raise RuntimeError('Registered 3072MiB worker memory budget exceeded; partial first result retained')
assert len(records)==count
(out/'frozen-predictions.json').write_text(json.dumps({'sequence':seq,'predictions':records,'seed_parts':report,
 'frozen_before_evaluation':True,'no_later_labels_or_RGB_changes_or_training':True,'source_SHA256':sha(Path(__file__)),
 'partition_SHA256':sha(Q/'seed_parts.py'),'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576},indent=2)+'\n')
del state,model,frames,logits;gc.collect()
