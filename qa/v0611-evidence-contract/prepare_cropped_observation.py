"""Freeze a contextual crop from the original confirmed-track bounds, not failures."""
from pathlib import Path
import json,hashlib
import numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1]
out=Q/'context-observation';out.mkdir(exist_ok=False)
scenes=json.loads((W/'qa/v0530-public-track/preregistration.json').read_text())['scenes']
records=[]
for key in 'ab':
    old=W/'qa/v0530-public-track'/key
    params=json.loads((old/'manual-corrected-request.json').read_text())
    folder=old/'library/brush-tracks'/params['remove_brush']['tracking']['id']
    union=None;inputs=[]
    for aid in params['ids']:
        p=folder/(aid+'.mask.png');mask=np.array(Image.open(p))>0
        union=mask if union is None else union|mask
        inputs.append({'id':aid,'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
    yy,xx=np.where(union);h,w=union.shape
    dx=max(64,int(np.ceil((xx.max()-xx.min()+1)*.15)))
    dy=max(64,int(np.ceil((yy.max()-yy.min()+1)*.15)))
    crop=[max(0,int(xx.min())-dx),max(0,int(yy.min())-dy),min(w,int(xx.max())+1+dx),min(h,int(yy.max())+1+dy)]
    seed=W/'qa/v0604-temporal-completion/seed'/(key+'.png')
    rows=next(s['source_paths_and_sha256'] for s in scenes if s['key']==key)
    records.append({'scene':key,'original_shape':[h,w],'crop':crop,'original_track_masks':inputs,
        'seed':str(seed),'seed_sha256':hashlib.sha256(seed.read_bytes()).hexdigest(),
        'source_rows':rows,'reference':0,'order':list(range(24))})
protocol={'method':'same SAM2.1 tiny temporal memory, original first brush only; fixed context crop',
    'crop_rule':'union bounds of all original fixed track masks plus 15 percent each axis, minimum 64 native pixels',
    'difference_from_QA0604':'more native detail per model input; QA0604 used the full sensor frame',
    'predictions_are_unconfirmed_suggestions':True,'manual_corrections_and_protected_background_not_relaxed':True,
    'source_geometry_order_reference_fixed':True,'no_new_model_weights_training_or_later_GT':True,
    'no_claim_whole_shadow_is_in_foreground_mask':True,'scenes':records}
(out/'protocol-before-inference.json').write_text(json.dumps(protocol,indent=2)+'\n')
print(json.dumps([{'scene':v['scene'],'crop':v['crop']} for v in records]))
