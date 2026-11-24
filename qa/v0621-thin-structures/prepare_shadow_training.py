"""Project development supervision from source11 only, never source30."""
from pathlib import Path
import json,hashlib
import numpy as np
from PIL import Image
from coco_rle import decode
Q=Path(__file__).resolve().parent;source=Q/'sources/soba-development-20000'
assert (source/'download-manifest.json').exists()
d=json.loads((Q/'soba-annotation-metadata/test.json').read_text());images=sorted([i for i in d['images'] if i['video_id']==11],key=lambda i:i['frame_id'])
out=source/'training-inputs';out.mkdir(exist_ok=False);records=[]
train=json.loads((source/'download-manifest.json').read_text());test=json.loads((Q/'sources/soba-7722331/download-manifest.json').read_text())
assert not ({r['SHA256'] for r in train['records']} & {r['SHA256'] for r in test['rows']})
for im in images:
    typed={1:np.zeros((im['height'],im['width']),bool),2:np.zeros((im['height'],im['width']),bool)}
    for ann in d['annotations']:
        if ann['image_id']!=im['id']:continue
        a=decode(ann['segmentation']);assert a.sum()==ann['area'];typed[ann['category_id']]|=a
    row={'frame':im['frame_id'],'RGB':str(source/'frames'/f"{im['frame_id']:05d}.jpg")}
    for key,cat in [('object',1),('shadow',2)]:
        p=out/f"{im['frame_id']:05d}-{key}.png";Image.fromarray(typed[cat].astype('uint8')*255).save(p);row[key]=str(p);row[key+'_SHA256']=hashlib.sha256(p.read_bytes()).hexdigest()
    records.append(row)
(out/'manifest.json').write_text(json.dumps({'source_video_id':11,'project_role':'development / supervised classical fitting',
 'official_test_release_reassigned_project_role_not_official_benchmark':True,'records':records,'no_identical_train_holdout_RGB_SHA':True,
 'holdout_source30_labels_not_written_here':True,'neural_training':False},indent=2)+'\n')
print('Prepared22 development frames, holdout source30 excluded',flush=True)
