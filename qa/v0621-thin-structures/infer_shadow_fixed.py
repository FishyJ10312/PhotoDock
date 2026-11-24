"""Frozen one-shot shadow inference. Held-out shadow labels cannot be opened."""
from pathlib import Path
import sys,json,hashlib,time,resource
Q=Path(__file__).resolve().parent
def guard(event,args):
    if event.startswith('socket.'): raise RuntimeError('Offline fixed inference')
    if event=='open' and isinstance(args[0],(str,bytes)):
        name=str(args[0])
        if any(s in name for s in ['evaluation-only-shadow','soba-annotation-metadata/test.json','training-inputs']):
            raise RuntimeError('Shadow evaluation/training labels are not inference inputs')
sys.addaudithook(guard)
import cv2,numpy as np
from PIL import Image
from shadow_features import features,associated_mask
cv2.setNumThreads(1)
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
model_dir=Q/'shadow-supervised-model-ml4';frozen=json.loads((model_dir/'frozen-model.json').read_text())
assert cv2.__version__=='4.12.0'
assert sha(model_dir/'shadow_rtrees.xml')==frozen['model_SHA256']
assert sha(Q/'shadow_features.py')==frozen['features_SHA256']
model=cv2.ml.RTrees_load(str(model_dir/'shadow_rtrees.xml'))
source=Q/'sources/soba-7722331';out=Q/'predictions/shadow-fixed/soba-7722331';out.mkdir(parents=True,exist_ok=False)
inputs=[{'frame':i,'RGB_SHA256':sha(source/'frames'/f'{i:05d}.jpg'),
         'object_SHA256':sha(source/'derived/object-inputs'/f'{i:05d}.png')} for i in range(21)]
(out/'before-predictions.json').write_text(json.dumps({'model':frozen,'inputs':inputs,'p':.95,'all_registered_frames':True,
    'official_object_masks_supplied_in_every_frame':True,'body_selection_held_constant':True,
    'classical_training_on_different_source':11,'source_level_holdout':30,
    'no_shadow_labels_or_network_in_prediction':True,'not_final_clean_RGB':True},indent=2)+'\n')
rows=[];start=time.monotonic()
for rec in inputs:
    i=rec['frame'];ip=source/'frames'/f'{i:05d}.jpg';mp=source/'derived/object-inputs'/f'{i:05d}.png'
    assert sha(ip)==rec['RGB_SHA256'] and sha(mp)==rec['object_SHA256']
    rgb=np.asarray(Image.open(ip).convert('RGB'));obj=np.asarray(Image.open(mp))>0
    f,roi=features(rgb,obj);flat=f.reshape(-1,14);index=np.flatnonzero(roi);prob=np.zeros(obj.shape,np.float32)
    for top in range(0,len(index),20000):
        ids=index[top:top+20000];votes=model.getVotes(flat[ids],0)
        classes=votes[0];counts=votes[1:];positive=np.flatnonzero(classes==1)
        assert len(positive)==1 and np.all(counts.sum(1)==64)
        prob.ravel()[ids]=counts[:,positive[0]]/counts.sum(1)
    result=associated_mask(prob,obj);p=out/f'{i:05d}.png';Image.fromarray(result.astype('uint8')*255).save(p)
    rows.append({'frame':i,'prediction_SHA256':sha(p),'extra_selected_pixels':int(result.sum()),
                 'max_vote_fraction':float(prob.max())})
    print(i,int(result.sum()),flush=True)
(out/'frozen-predictions.json').write_text(json.dumps({'records':rows,'frozen_before_any_shadow_scoring':True,
    'seconds':time.monotonic()-start,'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,
    'model_SHA256':frozen['model_SHA256'],'inference_SHA256':sha(Path(__file__)),
    'feature_SHA256':sha(Q/'shadow_features.py'),'RGB_unchanged':True},indent=2)+'\n')
