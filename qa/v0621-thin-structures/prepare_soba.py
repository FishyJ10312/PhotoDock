"""Official source masks: typed object-only classifier input, shadow withheld."""
from pathlib import Path
import json,hashlib,urllib.request
import numpy as np
from PIL import Image
from coco_rle import decode
Q=Path(__file__).resolve().parent;source=Q/'sources/soba-7722331'
license_path=Q/'COCO-LICENSE.txt'
if not license_path.exists():
    with urllib.request.urlopen('https://raw.githubusercontent.com/cocodataset/cocoapi/master/license.txt',timeout=15) as r:raw=r.read(8193)
    assert len(raw)<=8192 and b'Piotr Dollar' in raw;license_path.write_bytes(raw)
d=json.loads((Q/'soba-annotation-metadata/test.json').read_text());images=sorted([i for i in d['images'] if i['video_id']==30],key=lambda r:r['frame_id'])
dest=source/'derived';dest.mkdir(exist_ok=False);records=[]
for row in images:
    i=row['frame_id'];typed={1:np.zeros((row['height'],row['width']),bool),2:np.zeros((row['height'],row['width']),bool)};anns=[]
    for ann in d['annotations']:
        if ann['image_id']!=row['id']:continue
        mask=decode(ann['segmentation']);assert mask.shape==(row['height'],row['width']);assert int(mask.sum())==int(ann['area'])
        y,x=np.nonzero(mask)
        bounds=[int(x.min()),int(y.min()),int(x.max()-x.min()+1),int(y.max()-y.min()+1)] if len(x) else [0,0,0,0]
        assert np.allclose(bounds,ann['bbox']),('bbox',ann['id'],bounds,ann['bbox'])
        typed[ann['category_id']]|=mask;anns.append({'id':ann['id'],'category':ann['category_id'],'area':int(mask.sum()),'RLE_roundtrip_exact':True,'bbox_verified':True})
    paths={}
    for cat,folder in [(1,'object-inputs'),(2,'evaluation-only-shadow')]:
        p=dest/folder/f'{i:05d}.png';p.parent.mkdir(exist_ok=True);Image.fromarray(typed[cat].astype('uint8')*255).save(p)
        paths[str(cat)]={'path':str(p.relative_to(Q)),'SHA256':hashlib.sha256(p.read_bytes()).hexdigest(),'pixels':int(typed[cat].sum())}
    records.append({'frame':i,'annotations':anns,'masks':paths})
(dest/'official-mask-manifest.json').write_text(json.dumps({'source_annotation_SHA256':hashlib.sha256((Q/'soba-annotation-metadata/test.json').read_bytes()).hexdigest(),
 'records':records,'positive_shadow_frames':sum(r['masks']['2']['pixels']>0 for r in records),'total_shadow_pixels':sum(r['masks']['2']['pixels'] for r in records),
 'hard_vs_soft_not_separately_annotated':True,'no_RGB_or_prediction_or_model_used_in_label_conversion':True,'object_only_input_not_end_to_end_detection':True},indent=2)+'\n')
print('Official shadow positive frames',sum(r['masks']['2']['pixels']>0 for r in records),'pixels',sum(r['masks']['2']['pixels'] for r in records),flush=True)
