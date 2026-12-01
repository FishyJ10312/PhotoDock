"""Freeze all predictions before evaluation; first frame selection unchanged."""
from pathlib import Path
import json,hashlib,sys,time,resource
import cv2,numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(W));cv2.setNumThreads(1)
from brush_tracking import propagate_pair
from temporal_native_refine import refine
seq,mode=sys.argv[1:];assert seq in ('stroller','bike-packing','scooter-black') and mode in ('native','motion-native')
old=W/'qa/v0611-evidence-contract'
root=old/'external-evaluation'/seq if seq!='scooter-black' else Q/'holdout-sources/davis'
pred=old/'memory-observation'/seq if seq!='scooter-black' else Q/'holdout-forward'
out=Q/'predictions'/mode/seq;out.mkdir(parents=True,exist_ok=False)
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
frozen=json.loads((pred/'frozen-predictions.json').read_text())
def guard(event,args):
 if event=='open' and isinstance(args[0],(str,bytes)) and 'evaluation-only-labels' in str(args[0]):
  raise RuntimeError('Later GT is evaluation-only')
 if event.startswith('socket.'):raise RuntimeError('Offline algorithm')
sys.addaudithook(guard)
(out/'protocol-before-predictions.json').write_text(json.dumps({'method':mode,'module_SHA256':sha(Q/'temporal_native_refine.py'),
 'baseline_prediction_manifest_SHA256':sha(pred/'frozen-predictions.json'),'same_first_union_mask':True,'future_labels_not_inputs':True,
 'parameters_frozen':{'iterations':2,'foreground_seed_distance':3,'background_seed_distance':6,'native_margin':12,'seed':62001}},indent=2)+'\n')
records=[];start=time.monotonic()
cache={}
def load(i):
 if i not in cache:
  image=np.asarray(Image.open(root/'frames'/f'{i:05d}.jpg').convert('RGB')).copy()
  p=pred/f'{i:05d}.png';assert sha(p)==frozen['predictions'][i]['prediction_sha256']
  cache[i]=(image,np.asarray(Image.open(p))>0)
 return cache[i]
for i in range(24):
 rgb,mask=load(i)
 if i==0:result,report=mask.copy(),{'initial_selection_unchanged':True}
 else:
  witnesses=[]
  if mode=='motion-native' and i<23:
   for j in (i-1,i+1):
    other,selection=load(j);trusted,_,_=propagate_pair(other,rgb,selection);witnesses.append(trusted)
  result,report=refine(rgb,mask,witnesses)
 p=out/f'{i:05d}.png';Image.fromarray(result.astype('uint8')*255).save(p)
 records.append({'index':i,'prediction_sha256':sha(p),'report':report})
 cache={j:v for j,v in cache.items() if j>=i}
 print(seq,mode,i,report.get('added',0),report.get('removed',0),flush=True)
(out/'frozen-predictions.json').write_text(json.dumps({'sequence':seq,'predictions':records,'method':mode,'frozen_before_evaluation':True,
 'module_SHA256':sha(Q/'temporal_native_refine.py'),'seconds':time.monotonic()-start,
 'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,'no_later_labels_or_training_or_RGB_changes':True},indent=2)+'\n')
