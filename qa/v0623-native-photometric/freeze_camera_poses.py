"""Freeze coarse original RGB poses before native patch acceptance or GT scoring."""
from pathlib import Path
import sys,json,hashlib,time
import cv2,numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(W))
from stacking import AlignmentReference
from camera_perspective import CameraPerspective
from native_visible_patch import sample,bounded
cv2.setNumThreads(1);sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('Offline original camera evidence')
    if event=='open' and isinstance(args[0],(str,bytes)) and any(s in str(args[0]) for s in ['evaluation-only','training-inputs','soba-annotation-metadata/test.json']):raise RuntimeError('No GT pose acceptance')
sys.addaudithook(guard)
plan=json.loads((Q/'query-plan-frozen.json').read_text());out=Q/'camera-poses';out.mkdir(exist_ok=False)
def load(row):
    p=Path(row['RGB']);m=Path(row['object']);assert sha(p)==row['RGB_SHA256'] and sha(m)==row['object_SHA256']
    return np.asarray(Image.open(p).convert('RGB')),np.load(m)['masks'].any(0) if m.suffix=='.npz' else np.asarray(Image.open(m))>0
def project(matrix,points):return cv2.perspectiveTransform(np.asarray(points,np.float64)[None],matrix)[0]
for row in plan['rows']:
    records=[]
    if row['query_count']:
        target,obj=load(row['target_inputs']);candidate=np.load(row['query_path'])['candidate_full'];h,w=obj.shape
        yy,xx=np.meshgrid(np.linspace(16,h-17,48),np.linspace(16,w-17,64),indexing='ij');grid=np.column_stack([xx.ravel(),yy.ravel()]);zero=np.zeros((1,2))
        for j in row['neighbours']:
            source,so=load(row['all_inputs'][j]);blocked=obj|so
            try:
                cache=AlignmentReference(target);cache.mask=(~cv2.resize(blocked.astype(np.uint8),cache.size,interpolation=cv2.INTER_NEAREST).astype(bool)).astype(np.uint8)*255
                H,report=CameraPerspective(cache).estimate(source)
                other=AlignmentReference(source);other.mask=cache.mask.copy();B,backreport=CameraPerspective(other).estimate(target)
                if max(report['feature_residual_px'],backreport['feature_residual_px'])>.5:raise ValueError('Camera native feature median exceeds .5px')
                g=project(np.linalg.inv(H),grid);usable=bounded(g,so.shape)&~(sample(candidate.astype(np.float32),grid,zero)[:,0]>.001)&~(sample(so.astype(np.float32),g,zero)[:,0]>.001)
                delta=np.stack([sample(source[...,c],g,zero)[:,0]-sample(target[...,c],grid,zero)[:,0] for c in range(3)],axis=1)
                exp=bool(usable.sum()>=1024 and np.median(np.max(np.abs(delta[usable]),axis=1))<=6)
                records.append({'source':j,'status':'camera_measured','H_source_to_target':H.tolist(),'H_target_to_source_independently_fitted':B.tolist(),'report':report,'reverse_report':backreport,
                    'exposure_grid_valid':int(usable.sum()),'exposure_stable':exp,'global_pose_not_native_local_proof':True})
            except ValueError as e:records.append({'source':j,'status':'camera_rejected','reason':str(e)})
    else:records=[{'source':j,'status':'no_query_no_new_work'} for j in row['neighbours']]
    p=out/(row['name']+'.json');p.write_text(json.dumps({'name':row['name'],'records':records,'frozen_before_local_acceptance_or_evaluation':True},indent=2)+'\n')
    print(row['name'],row['query_count'],sum(r['status']=='camera_measured' for r in records),flush=True)
(out/'frozen-poses.json').write_text(json.dumps({'records':[{'name':r['name'],'SHA256':sha(out/(r['name']+'.json'))} for r in plan['rows']],
    'native_patch_helper_SHA256':sha(Q/'native_visible_patch.py'),'no_GT_or_local_residual_filter_for_pose_freeze':True},indent=2)+'\n')
