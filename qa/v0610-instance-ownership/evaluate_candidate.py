"""Full fixed-window diagnostics; same sources and exposures as previous QA."""
from pathlib import Path
import sys,json
Q=Path(__file__).resolve().parent;W=Q.parents[1];sys.path[:0]=[str(W)]
import numpy as np
from PIL import Image
from imaging import encode
stage=sys.argv[1];metrics=[];fixed=[];windows=json.loads((W/'qa/v0604-temporal-completion/final-fixed-windows.json').read_text())
for key in ('a','b'):
    before=np.array(Image.open(W/'qa/v0608-region-cohorts/composed-pinned'/key/'output.png'));after=np.array(Image.open(Q/stage/key/'replay-only-preview.png'));meta=json.loads((W/'qa/v0607-cohort-continuity/cache'/key/'meta.json').read_text());ox,oy,_,_=meta['box'];p=np.load(W/'qa/v0607-cohort-continuity/cache'/key/'pixels.npy',mmap_mode='r')
    refs=[('complete_rear_wheel',[2110,1240,2325,1890],[18,23]),('complete_later_wheel_frame',[2420,1190,2525,1685],[0,23])] if key=='a' else [('complete_late_wheels_feet',[180,590,440,665],[0,1,2]),('complete_main_frame',[555,485,715,580],[21,22,23])]
    for name,box,indices in refs:
        x,y,r,b=box;ref=encode(sum(np.array(p[i,y-oy:b-oy,x-ox:r-ox]) for i in indices)/len(indices));metrics.append({'scene':key,'window':name,'box':box,'same_group_reference_sources':indices,'RGB8_MAE_before_after':[float(np.abs(v[y:b,x:r].astype(float)-ref).mean()) for v in (before,after)],'reference_is_not_independent_or_dense_clean_truth':True})
    for row in [v for v in windows if v['scene']==key]:
        x,y,r,b=row['box'];d=np.abs(before[y:b,x:r].astype(int)-after[y:b,x:r]);fixed.append({'scene':key,'window':row['window'],'box':row['box'],'changed_pixels':int((d.max(-1)>0).sum()),'max_RGB_change':int(d.max()),'mean_RGB_change':float(d.mean())})
(Q/(stage+'-reference-metrics.json')).write_text(json.dumps(metrics,indent=2)+'\n');(Q/(stage+'-fixed-windows.json')).write_text(json.dumps(fixed,indent=2)+'\n');print(json.dumps({'references':metrics,'background_controls':[r for r in fixed if r['window'] in ('whole_parked_white_SUV','continuous_water_plume','water_jets_right','left_water_existing_core','left_water_existing_expanded','static_foreground_road','paving_foreground')]},indent=2))
