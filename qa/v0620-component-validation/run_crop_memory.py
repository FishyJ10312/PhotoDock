"""Object-scale temporal memory, same initial union and fixed forward proposal.

One crop is derived from the entire frozen forward trajectory, never labels.
Outside it the original forward proposal remains; output always native coords.
"""
from pathlib import Path
import sys,json,hashlib,time,resource,gc
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path[:0]=[str(W),str(W/'qa')];sys.dont_write_bytecode=True
def guard(event,args):
 if event.startswith('socket.'):raise RuntimeError('Offline fixed checkpoint')
 if event=='open' and isinstance(args[0],(str,bytes)) and 'evaluation-only-labels' in str(args[0]):raise RuntimeError('Future labels are evaluation-only')
sys.addaudithook(guard)
import numpy as np
from PIL import Image
import torch
torch.set_num_threads(2);torch.set_num_interop_threads(1)
from sam2.build_sam import build_sam2_video_predictor
import sam2.sam2_video_predictor as video
from lazy_sam_frames_v0522 import FrozenCropFrames
seq=sys.argv[1];assert seq in ['stroller','bike-packing','scooter-black']
old=W/'qa/v0611-evidence-contract';base=old/'memory-observation'/seq if seq!='scooter-black' else Q/'holdout-forward'
out=Q/'predictions/crop-memory'/seq;out.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
frozen=json.loads((base/'frozen-predictions.json').read_text());union=None
for rec in frozen['predictions']:
 p=base/f"{rec['index']:05d}.png";assert sha(p)==rec['prediction_sha256'];mask=np.asarray(Image.open(p))>0
 union=mask.copy() if union is None else union|mask
h,w=union.shape;yy,xx=np.nonzero(union);assert len(xx)
margin_x=max(64,round((xx.max()-xx.min()+1)*.1));margin_y=max(64,round((yy.max()-yy.min()+1)*.1))
crop=[max(0,int(xx.min())-margin_x),max(0,int(yy.min())-margin_y),min(w,int(xx.max())+margin_x+1),min(h,int(yy.max())+margin_y+1)]
container=base/'decoded-original-pixels' if seq!='scooter-black' else base/'lossless-RGB'
rows=[{'path':str(container/f'{i:05d}.png'),'sha256':sha(container/f'{i:05d}.png')} for i in range(24)]
seed=np.asarray(Image.open(base/'00000.png'))>0;x0,y0,x1,y1=crop
checkpoint=W/'qa/sam2-runtime-v0448/sam2.1_hiera_tiny.pt';assert sha(checkpoint)=='7402e0d864fa82708a20fbd15bc84245c2f26dff0eb43a4b5b93452deb34be69'
(out/'protocol-before-predictions.json').write_text(json.dumps({'method':'fixed forward-trajectory context crop, unchanged SAM2.1 tiny temporal memory',
 'checkpoint_SHA256':sha(checkpoint),'source_SHA256':sha(Path(__file__)),'baseline_manifest_SHA256':sha(base/'frozen-predictions.json'),
 'source_native_wh':[w,h],'crop_xyxy':crop,'margin_rule':'max64px or10percent per axis','threshold':0,
 'only_initial_union_mask_supplied':True,'outside_crop_retains_forward_proposal':True,'no_evaluation_label_input':True},indent=2)+'\n')
start=time.monotonic();model=build_sam2_video_predictor('configs/sam2.1/sam2.1_hiera_t.yaml',str(checkpoint),device='cpu',mode='eval',apply_postprocessing=False,vos_optimized=False)
frames=FrozenCropFrames(rows,crop)
def loader(video_path,image_size,offload_video_to_cpu,async_loading_frames,compute_device,**kwargs):return frames,y1-y0,x1-x0
video.load_video_frames=loader;records=[]
with torch.inference_mode():
 state=model.init_state(seq,offload_video_to_cpu=True,offload_state_to_cpu=True,async_loading_frames=False)
 model.add_new_mask(state,frame_idx=0,obj_id=1,mask=seed[y0:y1,x0:x1])
 for i,ids,logits in model.propagate_in_video(state,start_frame_idx=0,max_frame_num_to_track=24,reverse=False):
  assert ids==[1];result=np.asarray(Image.open(base/f'{i:05d}.png'))>0
  if i:result[y0:y1,x0:x1]=(logits[0,0]>0).cpu().numpy()
  else:assert np.array_equal(result,seed)
  p=out/f'{i:05d}.png';Image.fromarray(result.astype('uint8')*255).save(p);records.append({'index':i,'prediction_sha256':sha(p)});print(seq,'crop',i,int(result.sum()),flush=True)
assert len(records)==24
(out/'frozen-predictions.json').write_text(json.dumps({'sequence':seq,'predictions':records,'frozen_before_evaluation':True,
 'source_SHA256':sha(Path(__file__)),'crop_xyxy':crop,'seconds':time.monotonic()-start,
 'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,'no_later_labels_or_training_or_RGB_changes':True},indent=2)+'\n')
del state,model,frames,logits;gc.collect()
