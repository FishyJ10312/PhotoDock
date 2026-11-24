"""Same first-frame union selection, temporal memory instead of repeated DIS.

Later labels are never opened here. This is follow-up validation after the
preserved first project test, not another blind test and not model training.
"""
from pathlib import Path
import sys,json,hashlib,time,resource,gc
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path[:0]=[str(W),str(W/'qa')];sys.dont_write_bytecode=True
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('offline public evaluation')
sys.addaudithook(guard)
import numpy as np
from PIL import Image
import torch
torch.set_num_threads(2);torch.set_num_interop_threads(1)
from sam2.build_sam import build_sam2_video_predictor
import sam2.sam2_video_predictor as video
from lazy_sam_frames_v0522 import FrozenCropFrames
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
seq=sys.argv[1];assert seq in ('stroller','bike-packing');root=Q/'external-evaluation'/seq
dest=Q/'memory-observation'/seq;dest.mkdir(parents=True,exist_ok=False)
manifest=json.loads((Q/'external-evaluation/download-manifest.json').read_text())
expected={str((Q/v['path']).resolve()):v['sha256'] for v in manifest['records']}
protocol={'method':'unchanged SAM2.1 tiny video memory, full native sensor source',
    'first_selection':'identical complete first-frame union as DIS baseline; an upper bound',
    'first_model_threshold':0,'main':0,'order':list(range(24)),
    'after_first_project_evaluation_not_blind':True,'later_labels_used_as_inputs':False,
    'no_model_training':True,'no_claim_of_shadow_or_removal_quality':True,
    'selected_method_not_tuned_to_the_later_annotations':True}
(dest/'protocol-before-predictions.json').write_text(json.dumps(protocol,indent=2)+'\n')
transcode=dest/'decoded-original-pixels';transcode.mkdir();rows=[];start=time.monotonic()
for i in range(24):
    p=root/'frames'/f'{i:05d}.jpg';assert sha(p)==expected[str(p.resolve())]
    rgb=Image.open(p).convert('RGB');target=transcode/f'{i:05d}.png';rgb.save(target,compress_level=1)
    # Lossless container conversion; original JPEG byte hash stays unchanged.
    assert np.array_equal(np.array(Image.open(target)),np.array(rgb))
    rows.append({'path':str(target),'sha256':sha(target),'original_jpeg_sha256':sha(p)})
w,h=rgb.size;seedpath=root/'selection-input/00000.png';seed=np.array(Image.open(seedpath));seed=(seed>0)&(seed<255)
assert seed.shape==(h,w)
checkpoint=W/'qa/sam2-runtime-v0448/sam2.1_hiera_tiny.pt'
assert sha(checkpoint)=='7402e0d864fa82708a20fbd15bc84245c2f26dff0eb43a4b5b93452deb34be69'
model=build_sam2_video_predictor('configs/sam2.1/sam2.1_hiera_t.yaml',str(checkpoint),device='cpu',mode='eval',apply_postprocessing=False,vos_optimized=False)
frames=FrozenCropFrames(rows,[0,0,w,h])
def loader(video_path,image_size,offload_video_to_cpu,async_loading_frames,compute_device,**kwargs):
    assert video_path==seq and image_size==1024 and str(compute_device)=='cpu'
    return frames,h,w
video.load_video_frames=loader;records=[]
with torch.inference_mode():
    state=model.init_state(seq,offload_video_to_cpu=True,offload_state_to_cpu=True,async_loading_frames=False)
    model.add_new_mask(state,frame_idx=0,obj_id=1,mask=seed)
    for i,ids,logits in model.propagate_in_video(state,start_frame_idx=0,max_frame_num_to_track=24,reverse=False):
        assert ids==[1];mask=seed if i==0 else (logits[0,0]>0).cpu().numpy()
        target=dest/f'{i:05d}.png';Image.fromarray(mask.astype(np.uint8)*255).save(target)
        records.append({'index':i,'prediction_sha256':sha(target)});print(seq,i,int(mask.sum()),flush=True)
assert len(records)==24
assert all(sha(root/'frames'/f'{i:05d}.jpg')==row['original_jpeg_sha256'] for i,row in enumerate(rows))
result={'sequence':seq,'predictions':records,'source_width':w,'source_height':h,
    'frozen_before_evaluation':True,'after_first_project_evaluation_not_blind':True,
    'first_mask_identical_to_first_baseline':True,'later_ground_truth_read_by_prediction_script':False,
    'official_masks_do_not_provide_cast_shadow_truth':True,'model_training':False,
    'scope':'tracking only, unconfirmed review candidate, not final RGB or background proof',
    'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'frozen-predictions.json').write_text(json.dumps(result,indent=2)+'\n')
del state,model,frames,logits;gc.collect();print(seq,'complete',result['seconds'],result['peak_MiB'],flush=True)
