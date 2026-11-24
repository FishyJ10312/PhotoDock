"""Known water/background mask regressions after predictions were frozen."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1];old=W/'qa/v0553-p0-dataset'
sys.path.insert(0,str(W/'qa/v0620-component-validation'));from baseline_components import metrics
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
scene=next(x for x in json.loads((old/'inference-plan.json').read_text())['scenes'] if x['id']=='blackswan')
pred=Q/'predictions/native-temporal-provenance/blackswan';frozen=json.loads((pred/'frozen-predictions.json').read_text());rows=[]
protected_box=[1250,620,1860,1030]
for i,rec in enumerate(frozen['predictions']):
    p=pred/f'{i:05d}.png';assert sha(p)==rec['prediction_sha256'];a=np.asarray(Image.open(p))>0
    base=np.load(old/'predictions/candidate/blackswan'/f'{i:02d}.npz')['masks'].any(0)
    gt=np.asarray(Image.open(old/'data/blackswan/evaluation-only'/(Path(scene['frames'][i]['path']).stem+'.png')))
    x0,y0,x1,y1=protected_box
    rows.append({'frame':i,'original_source_frame':scene['frames'][i]['source_frame'],'baseline':metrics(base,gt),'candidate':metrics(a,gt),
        'new_background_exclusion':int((a&~base&(gt==0)).sum()),
        'fixed_water_window_added':int((a&~base)[y0:y1,x0:x1].sum()),
        'fixed_water_window_removed':int((~a&base)[y0:y1,x0:x1].sum())})
result={'sequence':'known blackswan12','rows':rows,'fixed_water_box':protected_box,
    'water_box_source':'QA0553 source-only assistant draft, not independently reviewed gold',
    'new_background_exclusions':sum(r['new_background_exclusion'] for r in rows),
    'fixed_water_window_added':sum(r['fixed_water_window_added'] for r in rows),
    'fixed_water_window_removed':sum(r['fixed_water_window_removed'] for r in rows),
    'background_not_all_certified_water':True,'no_final_long_exposure_RGB_or_trail_certification':True,
    'baseline_FN':sum(r['baseline']['FN'] for r in rows[1:]),'candidate_FN':sum(r['candidate']['FN'] for r in rows[1:]),
    'baseline_FP':sum(r['baseline']['FP'] for r in rows[1:]),'candidate_FP':sum(r['candidate']['FP'] for r in rows[1:]),
    'frames_with_more_visible_FG_missed':[r['frame'] for r in rows[1:] if r['candidate']['FN']>r['baseline']['FN']]}
p=Q/'known-water-first-evaluation.json';assert not p.exists();p.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k!='rows'},indent=2))
