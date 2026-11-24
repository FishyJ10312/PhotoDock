"""Freeze predictions before reading any post-first-frame annotation."""
from pathlib import Path
import sys,json,hashlib,time,resource
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(W))
import cv2,numpy as np
from PIL import Image
from brush_tracking import propagate_pair
cv2.setNumThreads(1);seq=sys.argv[1];root=Q/'external-evaluation'/seq
dest=Q/'independent-first-predictions'/seq;dest.mkdir(parents=True,exist_ok=False);start=time.monotonic()
manifest=json.loads((Q/'external-evaluation/download-manifest.json').read_text());expected={str((Q/v['path']).resolve()):v['sha256'] for v in manifest['records']}
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def frame(i):
 p=root/'frames'/f'{i:05d}.jpg';assert digest(p)==expected[str(p.resolve())]
 return np.array(Image.open(p).convert('RGB'))
previous=frame(0);first=root/'selection-input/00000.png';labels=np.array(Image.open(first));mask=(labels>0)&(labels<255)
assert mask.shape==previous.shape[:2];assert digest(first)==expected[str((root/'evaluation-only-labels/00000.png').resolve())]
uncertain=np.zeros_like(mask);records=[]
for index in range(24):
 if index:
  current=frame(index);mask,uncertain,report=propagate_pair(previous,current,mask,uncertain);previous=current
 else:report={'reference':True,'selection_is_complete_official_first_frame_mask_upper_bound':True}
 path=dest/f'{index:05d}.png';Image.fromarray(mask.astype(np.uint8)*255).save(path)
 Image.fromarray(uncertain.astype(np.uint8)*255).save(dest/f'{index:05d}-uncertain.png')
 records.append({'index':index,'prediction_sha256':digest(path),'report':report});print(seq,index,'selected',int(mask.sum()),'uncertain',int(uncertain.sum()),flush=True)
result={'sequence':seq,'predictions':records,'source_width':previous.shape[1],'source_height':previous.shape[0],
 'scope':'production source-coordinate brush propagation baseline, not final composition or new removal algorithm',
 'first_24_native_frames_no_resize_of_ground_truth':True,'later_ground_truth_read_by_prediction_script':False,
 'perfect_first_selection_is_a_controlled_upper_bound_not_ordinary_brush_accuracy':True,
 'official_masks_do_not_provide_cast_shadow_truth':True,'not_proven_unseen_in_pretraining':True,
 'frozen_before_evaluation':True,'model_training':False,'new_neural_inference':False,
 'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576}
(dest/'frozen-predictions.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='predictions'},indent=2))
