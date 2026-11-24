"""Offline contextual observation; no user records, RGB editing or composition."""
from pathlib import Path
import sys,json,hashlib,time,resource,gc
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.dont_write_bytecode=True
sys.path[:0]=[str(W),str(W/'qa')]
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('offline public-image experiment')
sys.addaudithook(guard)
import numpy as np
from PIL import Image
import torch
torch.set_num_threads(2);torch.set_num_interop_threads(1)
from sam2.build_sam import build_sam2_video_predictor
import sam2.sam2_video_predictor as video
from lazy_sam_frames_v0522 import FrozenCropFrames
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
key=sys.argv[1];protocol=Q/'context-observation/protocol-before-inference.json'
spec=next(v for v in json.loads(protocol.read_text())['scenes'] if v['scene']==key)
dest=protocol.parent/key;dest.mkdir(exist_ok=False)
seedpath=Path(spec['seed']);assert sha(seedpath)==spec['seed_sha256']
seed=np.array(Image.open(seedpath))>0;h,w=spec['original_shape'];x,y,r,b=spec['crop']
assert seed.shape==(h,w) and not np.any(seed[:y]) and not np.any(seed[b:])
assert not np.any(seed[:,:x]) and not np.any(seed[:,r:])
checkpoint=W/'qa/sam2-runtime-v0448/sam2.1_hiera_tiny.pt'
assert sha(checkpoint)=='7402e0d864fa82708a20fbd15bc84245c2f26dff0eb43a4b5b93452deb34be69'
start=time.monotonic()
model=build_sam2_video_predictor('configs/sam2.1/sam2.1_hiera_t.yaml',str(checkpoint),device='cpu',mode='eval',apply_postprocessing=False,vos_optimized=False)
frames=FrozenCropFrames(spec['source_rows'],spec['crop'])
def loader(video_path,image_size,offload_video_to_cpu,async_loading_frames,compute_device,**kwargs):
    assert video_path==key and image_size==1024 and str(compute_device)=='cpu'
    return frames,b-y,r-x
video.load_video_frames=loader;records=[]
with torch.inference_mode():
    state=model.init_state(key,offload_video_to_cpu=True,offload_state_to_cpu=True,async_loading_frames=False)
    model.add_new_mask(state,frame_idx=0,obj_id=1,mask=seed[y:b,x:r])
    for i,ids,logits in model.propagate_in_video(state,start_frame_idx=0,max_frame_num_to_track=24,reverse=False):
        assert ids==[1]
        mask=np.zeros((h,w),bool);mask[y:b,x:r]=(logits[0,0]>0).cpu().numpy()
        if i==0:mask=seed.copy()
        target=dest/f'{i:02d}.png';Image.fromarray(mask.astype(np.uint8)*255).save(target)
        records.append({'index':i,'mask_sha256':sha(target),'pixels':int(mask.sum())})
        print(key,i,records[-1]['pixels'],flush=True)
assert len(records)==24
assert sha(seedpath)==spec['seed_sha256'] and all(sha(v['path'])==v['sha256'] for v in spec['source_rows'])
result={'scene':key,'records':records,'crop':spec['crop'],'protocol_sha256':sha(protocol),
        'same_original_seed':True,'fixed_original_order_main':True,'later_labels_or_diagnostic_points_used':False,
        'training':False,'new_checkpoint':False,'raw_RGB_modified':False,
        'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,
        'loader':frames.stats,'status':'unconfirmed research proposal'}
(dest/'result.json').write_text(json.dumps(result,indent=2)+'\n')
del state,model,frames,logits;gc.collect()
print(key,'complete',result['seconds'],result['peak_MiB'],flush=True)
