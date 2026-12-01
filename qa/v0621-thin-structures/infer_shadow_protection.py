"""Fixed RF on registered known-negative scenes, no future GT/regions as inputs."""
from pathlib import Path
import sys,json,hashlib,time,resource
Q=Path(__file__).resolve().parent
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('Offline protection inference')
    if event=='open' and isinstance(args[0],(str,bytes)) and any(x in str(args[0]) for x in ['evaluation-only','training-inputs','soba-annotation-metadata/test.json']):raise RuntimeError('Evaluation labels are withheld')
sys.addaudithook(guard)
import cv2,numpy as np
from PIL import Image
from shadow_features import features,associated_mask
cv2.setNumThreads(1);sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
model_dir=Q/'shadow-supervised-model-ml4';frozen=json.loads((model_dir/'frozen-model.json').read_text())
assert sha(model_dir/'shadow_rtrees.xml')==frozen['model_SHA256'] and sha(Q/'shadow_features.py')==frozen['features_SHA256']
model=cv2.ml.RTrees_load(str(model_dir/'shadow_rtrees.xml'));plan=json.loads((Q/'shadow-protection-before-inference.json').read_text())
out=Q/'predictions/shadow-fixed/protection';out.mkdir(parents=True,exist_ok=False);rows=[];start=time.monotonic()
for rec in plan['rows']:
    ip=Path(rec['RGB']);mp=Path(rec['object']);assert sha(ip)==rec['RGB_SHA256'] and sha(mp)==rec['object_SHA256']
    rgb=np.asarray(Image.open(ip).convert('RGB'));obj=(np.asarray(Image.open(mp))>0) if rec['mask_format']=='png' else np.load(mp)['masks'].any(0)
    f,roi=features(rgb,obj);flat=f.reshape(-1,14);index=np.flatnonzero(roi);prob=np.zeros(obj.shape,np.float32)
    for top in range(0,len(index),20000):
        ids=index[top:top+20000];votes=model.getVotes(flat[ids],0);classes=votes[0];counts=votes[1:];positive=np.flatnonzero(classes==1)
        assert len(positive)==1 and np.all(counts.sum(1)==64);prob.ravel()[ids]=counts[:,positive[0]]/counts.sum(1)
    result=associated_mask(prob,obj);p=out/f"{rec['sequence']}-{rec['frame']:05d}.png";Image.fromarray(result.astype(np.uint8)*255).save(p)
    rows.append({'sequence':rec['sequence'],'frame':rec['frame'],'prediction_SHA256':sha(p),'extra_selected_pixels':int(result.sum())});print(rec['sequence'],rec['frame'],int(result.sum()),flush=True)
(out/'frozen-predictions.json').write_text(json.dumps({'rows':rows,'all_predictions_frozen_before_evaluation':True,
    'model_SHA256':frozen['model_SHA256'],'features_SHA256':frozen['features_SHA256'],'no_protected_ROI_or_GT_supplied':True,
    'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576},indent=2)+'\n')
