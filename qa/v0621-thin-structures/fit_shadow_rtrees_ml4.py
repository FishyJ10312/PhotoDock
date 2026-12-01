"""One fixed classical supervised fit; no neural training or private photos."""
from pathlib import Path
import sys,json,hashlib,time,resource
Q=Path(__file__).resolve().parent
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('Offline training')
    if event=='open' and isinstance(args[0],(str,bytes)) and any(x in str(args[0]) for x in ['soba-7722331','soba-annotation-metadata/test.json','evaluation-only-shadow']):raise RuntimeError('Independent source30/labels are withheld from fitting')
sys.addaudithook(guard)
import cv2,numpy as np
from PIL import Image
from shadow_features import features
cv2.setNumThreads(1);cv2.setRNGSeed(62101);rng=np.random.default_rng(62101)
manifest=Q/'sources/soba-development-20000/training-inputs/manifest.json';data=json.loads(manifest.read_text());X=[];Y=[];rows=[];start=time.monotonic()
assert cv2.__version__=='4.12.0' and hasattr(cv2,'ml')
out=Q/'shadow-supervised-model-ml4';out.mkdir(exist_ok=False)
(out/'fit-before-data.json').write_text(json.dumps({'method':'OpenCV RTrees','trees':64,'depth':12,'min_sample_count':16,'seed':62101,'positive_per_frame':1500,'negative_per_frame':3000,'fixed_probability':.95,
 'features_SHA256':hashlib.sha256((Q/'shadow_features.py').read_bytes()).hexdigest(),'training_manifest_SHA256':hashlib.sha256(manifest.read_bytes()).hexdigest(),
 'no_holdout_or_neural_training_or_product_distribution':True},indent=2)+'\n')
for row in data['records']:
    rgb=np.asarray(Image.open(row['RGB']).convert('RGB'));obj=np.asarray(Image.open(row['object']))>0;shadow=np.asarray(Image.open(row['shadow']))>0
    f,roi=features(rgb,obj);positive=np.flatnonzero(roi&shadow);negative=np.flatnonzero(roi&~shadow)
    pos=rng.choice(positive,min(1500,len(positive)),replace=False);neg=rng.choice(negative,min(3000,len(negative)),replace=False)
    index=np.concatenate([pos,neg]);X.append(f.reshape(-1,14)[index]);Y.append(np.r_[np.ones(len(pos),np.int32),np.zeros(len(neg),np.int32)])
    rows.append({'frame':row['frame'],'positive':len(pos),'negative':len(neg)});print(row['frame'],len(pos),len(neg),flush=True)
model=cv2.ml.RTrees_create();model.setMaxDepth(12);model.setMinSampleCount(16);model.setMaxCategories(2);model.setActiveVarCount(0)
model.setTermCriteria((cv2.TERM_CRITERIA_MAX_ITER,64,0));assert model.train(np.concatenate(X),cv2.ml.ROW_SAMPLE,np.concatenate(Y))
p=out/'shadow_rtrees.xml';model.save(str(p))
(out/'frozen-model.json').write_text(json.dumps({'model_SHA256':hashlib.sha256(p.read_bytes()).hexdigest(),'source_video_id':11,'holdout_source_id':30,
 'supervised_classical_training_performed':True,'neural_weight_training':False,'records':rows,'seconds':time.monotonic()-start,
 'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,'features_SHA256':hashlib.sha256((Q/'shadow_features.py').read_bytes()).hexdigest(),
 'not_licensed_or_approved_for_product_distribution_by_this_experiment':True},indent=2)+'\n')
print('TRAINED ONE FIXED CLASSICAL MODEL, holdout not opened',flush=True)
