"""Frozen public repro: actual water samples and missed foreground rays."""
from pathlib import Path
import json,sys
Q=Path(__file__).resolve().parent;W=Q.parents[1]
import numpy as np
stage=Path(sys.argv[1]).resolve();label=sys.argv[2]
report={'stage':str(stage.relative_to(W)),'water':[],'known_missed_foreground':[]}
windows=json.loads((W/'qa/v0604-temporal-completion/final-fixed-windows.json').read_text())
for key in 'ab':
    meta=json.loads((W/'qa/v0607-cohort-continuity/cache'/key/'meta.json').read_text());ox,oy,r,b=meta['box']
    baseline=np.load(W/'qa/v0608-region-cohorts/plans-coverage-pinned'/key/'eligible.npy',mmap_mode='r')
    after=np.load(stage/key/'eligible.npy',mmap_mode='r')
    if key=='b':
        for row in windows:
            if row['scene']!=key or row['window'] not in ('continuous_water_plume','water_jets_right','left_water_existing_core','left_water_existing_expanded'):continue
            x,y,rr,bb=row['box'];x=max(x,ox);y=max(y,oy);rr=min(rr,r);bb=min(bb,b)
            change=int((baseline[:,y-oy:bb-oy,x-ox:rr-ox]!=after[:,y-oy:bb-oy,x-ox:rr-ox]).sum()) if rr>x and bb>y else 0
            report['water'].append({'window':row['window'],'changed_source_samples':change})
    for index,x,y in ([ (8,2587,1010) ] if key=='a' else [ (20,501,574) ]):
        report['known_missed_foreground'].append({'scene':key,'index':index,'world_xy':[x,y],'still_in_output_mean':bool(after[index,y-oy,x-ox])})
report['water_pass']=all(v['changed_source_samples']==0 for v in report['water'])
report['sparse_miss_pass']=not any(v['still_in_output_mean'] for v in report['known_missed_foreground'])
report['sparse_points_are_not_complete_subject_acceptance']=True
(Q/(label+'-repro.json')).write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
assert report['water_pass'] and report['sparse_miss_pass'],'Frozen water or known foreground remains wrong'
