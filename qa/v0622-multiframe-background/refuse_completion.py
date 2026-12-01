"""No new RGB work; reuse already frozen native proposals and measured conflicts."""
from pathlib import Path
import sys,json,hashlib
import numpy as np
from PIL import Image
from completion_conflict import complete_with_conflicts
Q=Path(__file__).resolve().parent;W=Q.parents[1]
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('Offline proposal fusion')
    if event=='open' and isinstance(args[0],(str,bytes)) and any(x in str(args[0]) for x in ['evaluation-only','training-inputs']):raise RuntimeError('No GT as fusion input')
sys.addaudithook(guard)
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest();out=Q/'predictions-conflict/structure/bike-packing';out.mkdir(parents=True,exist_ok=False)
protocol={'fixed_targets':[8,9,21,22],'hypothesis':'Three additional foreground-motion votes were an unproven new completion hurdle. Preserve the original two-sided native proposal, veto only contradictory measured3-view static background. Original geometry/background3-source/RGB join release gates are not changed.',
 'same_first_native_FG2_and_reverse_semantic_FG_support_as_QA0621':True,'same_frozen_camera_and_motion_observations':True,
 'all_existing_semantic_pixels_kept':True,'no_confirmation_or_clean_RGB_claim':True,'helper_SHA256':sha(Q/'completion_conflict.py')}
(out/'before-predictions.json').write_text(json.dumps(protocol,indent=2)+'\n');rows=[]
for i in protocol['fixed_targets']:
    p=W/'qa/v0611-evidence-contract/memory-observation/bike-packing'/f'{i:05d}.png';proposal=W/'qa/v0621-thin-structures/predictions/native-temporal-provenance/bike-packing'/f'{i:05d}.png'
    ep=Q/'predictions-mixed-cohort/structure/bike-packing'/f'{i:05d}-evidence.npz';e=np.load(ep)
    a=np.asarray(Image.open(p))>0;b=np.asarray(Image.open(proposal))>0;result,report=complete_with_conflicts(a,b,e['static_dark'])
    dest=out/f'{i:05d}.png';Image.fromarray(result.astype(np.uint8)*255).save(dest);rows.append({'index':i,'prediction_SHA256':sha(dest),'baseline_SHA256':sha(p),'native_proposal_SHA256':sha(proposal),'frozen_evidence_SHA256':sha(ep),'report':report})
(out/'frozen-predictions.json').write_text(json.dumps({'predictions':rows,'all_four_frozen_before_scoring':True,'no_new_model_training_or_camera_or_motion_recomputation':True,'helper_SHA256':sha(Q/'completion_conflict.py'),'review_required':True},indent=2)+'\n')
print('Frozen four completion-conflict proposals without opening evaluation labels')
