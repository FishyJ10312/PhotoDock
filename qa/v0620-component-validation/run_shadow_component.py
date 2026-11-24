"""Shadow classifier cannot open evaluation labels; classify on copied RGB only."""
from pathlib import Path
import sys,json,hashlib,importlib.util,time,resource
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path.insert(0,str(W))
def guard(event,args):
 if event.startswith('socket.'):raise RuntimeError('Offline component')
 if event=='open' and isinstance(args[0],(str,bytes)) and any(s in str(args[0]) for s in ['groundtruth','evaluation-only-labels']):raise RuntimeError('Shadow labels withheld from classifier')
sys.addaudithook(guard)
import cv2,numpy as np
from PIL import Image
from shadow_exposure import normalize_classification
split,mode=sys.argv[1:];assert split in ['development','holdout','supplement'] and mode in ['baseline','exposure','consensus']
out=Q/'shadow-predictions'/mode/split;out.mkdir(parents=True,exist_ok=False)
source=Q/('candidate-source' if mode=='consensus' else 'baseline-source')/'attached_shadows.py'
spec=importlib.util.spec_from_file_location('frozen_shadow',source);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
manifest=Q/'shadow-inputs'/split/'input-manifest.json';rows=json.loads(manifest.read_text())['rows'];rgb=[];excluded=[];strong=[]
for row in rows:
 p=Path(row['image']);assert sha(p)==row['image_SHA256'];rgb.append(np.asarray(Image.open(p).convert('RGB')))
 mo=np.asarray(Image.open(row['motion']))>0;un=np.asarray(Image.open(row['unknown']))>0;excluded.append(mo|un);strong.append(mo)
rgb=np.stack(rgb).astype('float32')/255;pixels=np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4)
excluded=np.stack(excluded);valid=np.ones_like(excluded);supports=[]
for mask,exc in zip(strong,excluded):
 _,_,stats,_=cv2.connectedComponentsWithStats(mask.astype('uint8'),8)
 boxes=[[*map(float,s[:4]),1.] for s in stats[1:] if s[4]>=32 and s[2]>=3 and s[3]>=8]
 supports.append(m.person_foot_support(mask,exc,boxes))
tiles,links,tile_report=m.choose_tiles(supports,pixels.shape[1:]);prediction=np.zeros_like(excluded);reports=[];start=time.monotonic()
work,norm=normalize_classification(pixels,valid,excluded) if mode=='exposure' else (pixels,{'baseline':True})
(out/'protocol-before-predictions.json').write_text(json.dumps({'method':mode,'input_manifest_SHA256':sha(manifest),
 'actual_source_SHA256':sha(source),'normalizer_SHA256':sha(Q/'shadow_exposure.py'),'reference_SHA256':sha(Q/'shadow_reference.py'),
 'conditional_motion_unknown_given':True,'hard_shadow_truth_is_not_an_input':True,'tile_report':tile_report},indent=2)+'\n')
for tile in tiles:
 x0,y0,x1,y1=tile
 extra,report=m.tile_exclusions(work[:,y0:y1,x0:x1],valid[:,y0:y1,x0:x1],excluded[:,y0:y1,x0:x1],supports,links,tile)
 prediction[:,y0:y1,x0:x1]|=extra;reports.append(report)
records=[]
for i,pred in enumerate(prediction):
 p=out/f'{i:02d}.png';Image.fromarray(pred.astype('uint8')*255).save(p);records.append({'index':i,'SHA256':sha(p)})
(out/'frozen-predictions.json').write_text(json.dumps({'records':records,'reports':reports,'normalization':norm,'seconds':time.monotonic()-start,
 'peak_MiB':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1048576,'frozen_before_shadow_evaluation':True,
 'conditional_component_not_end_to_end':True,'original_sample_RGB_unchanged':True},indent=2)+'\n')
print(split,mode,'selected',int(prediction.sum()),'normalization',norm,flush=True)
