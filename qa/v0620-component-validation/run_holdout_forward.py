"""Same frozen forward-memory baseline on the new source, no later GT reads."""
from pathlib import Path
import sys,json,hashlib,time,resource,gc
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path[:0]=[str(W),str(W/'qa')];sys.dont_write_bytecode=True
def guard(event,args):
 if event.startswith('socket.'):raise RuntimeError('Offline fixed-checkpoint inference')
 if event=='open' and isinstance(args[0],(str,bytes)) and 'evaluation-only-labels' in str(args[0]):raise RuntimeError('Holdout labels are not inference inputs')
sys.addaudithook(guard)
import numpy as np
from PIL import Image
import torch
torch.set_num_threads(2);torch.set_num_interop_threads(1)
from sam2.build_sam import build_sam2_video_predictor
import sam2.sam2_video_predictor as video
from lazy_sam_frames_v0522 import FrozenCropFrames
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
root=Q/'holdout-sources/davis';out=Q/'holdout-forward';out.mkdir(exist_ok=False)
manifest=json.loads((root/'download-manifest.json').read_text());rows=[];start=time.monotonic();lossless=out/'lossless-RGB';lossless.mkdir()
for rec in manifest['records']:
 if rec['kind']!='image':continue
 p=Q/rec['path'];assert sha(p)==rec['SHA256']
 with Image.open(p) as image:rgb=image.convert('RGB')
 target=lossless/f"{rec['index']:05d}.png";rgb.save(target,compress_level=1)
 rows.append({'path':str(target),'sha256':sha(target)})
w,h=rgb.size;seed=np.asarray(Image.open(root/'selection-input/00000.png'));seed=(seed>0)&(seed<255)
checkpoint=W/'qa/sam2-runtime-v0448/sam2.1_hiera_tiny.pt'
assert sha(checkpoint)=='7402e0d864fa82708a20fbd15bc84245c2f26dff0eb43a4b5b93452deb34be69'
(out/'protocol-before-predictions.json').write_text(json.dumps({'checkpoint_SHA256':sha(checkpoint),'threshold':0,'postprocessing':False,'only_initial_union_mask_supplied':True,'no_later_groundtruth':True,'source_native_wh':[w,h]},indent=2)+'\n')
model=build_sam2_video_predictor('configs/sam2.1/sam2.1_hiera_t.yaml',str(checkpoint),device='cpu',mode='eval',apply_postprocessing=False,vos_optimized=False)
frames=FrozenCropFrames(rows,[0,0,w,h])
def loader(video_path,image_size,offload_video_to_cpu,async_loading_frames,compute_device,**kwargs):return frames,h,w
video.load_video_frames=loader;records=[]
with torch.inference_mode():
 state=model.init_state('scooter-black',offload_video_to_cpu=True,offload_state_to_cpu=True,async_loading_frames=False)
 model.add_new_mask(state,frame_idx=0,obj_id=1,mask=seed)
 for i,ids,logits in model.propagate_in_video(state,start_frame_idx=0,max_frame_num_to_track=24,reverse=False):
  assert ids==[1];mask=seed if i==0 else (logits[0,0]>0).cpu().numpy()
  p=out/f'{i:05d}.png';Image.fromarray(mask.astype('uint8')*255).save(p);records.append({'index':i,'prediction_sha256':sha(p)});print('holdout-forward',i,int(mask.sum()),flush=True)
assert len(records)==24
(out/'frozen-predictions.json').write_text(json.dumps({'sequence':'scooter-black','predictions':records,'frozen_before_evaluation':True,'no_later_groundtruth':True,'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,'checkpoint_SHA256':sha(checkpoint),'model_training':False},indent=2)+'\n')
del state,model,frames,logits;gc.collect()
