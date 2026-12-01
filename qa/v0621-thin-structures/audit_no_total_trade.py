"""Audit every frame/instance; aggregate component gains cannot hide missed parts."""
from pathlib import Path
import json
Q=Path(__file__).resolve().parent;cases={}
for split in ['development','protection']:
    path=Q/f'native-temporal-provenance-{split}-first-evaluation.json';data=json.loads(path.read_text())
    for seq,s in data['sequences'].items():
        regressions=[]
        for row in s['rows'][1:]:
            a,b=row['candidate'],row['baseline'];bad={k:a[k]-b[k] for k in ['FN','slim_FN','lower_FN','FP'] if a[k]>b[k]}
            for key,recall in a['per_instance_recall'].items():
                if recall<b['per_instance_recall'][key]:bad['instance_'+key+'_recall_delta']=recall-b['per_instance_recall'][key]
            if a['thin_recall']<b['thin_recall']:bad['boundary2px_recall_delta']=a['thin_recall']-b['thin_recall']
            if bad:regressions.append({'frame':row['frame'],'regressions':bad})
        cases[seq]={'aggregate_component_gate':s['component_gate'],'frame_and_instance_no_trade_passed':not regressions,
                    'strict_whole_visible_FG_complete':s['strict_whole_annotated_visible_FG_retained'],'regressions':regressions,
                    'adopted':False}
result={'cases':cases,'same_frozen_predictions_no_model_or_parameter_changes':True,
    'original_aggregate_gate_not_sufficient_for_user_completeness_requirement':True,
    'whole_leg_wheel_shadow_certification_not_supplied_by_geometric_proxies':True}
p=Q/'strict-structure-qualification.json';assert not p.exists();p.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:{x:y for x,y in v.items() if x!='regressions'} for k,v in cases.items()},indent=2))
