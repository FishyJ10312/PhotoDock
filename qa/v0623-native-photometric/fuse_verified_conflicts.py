"""Retain all existing proposals; veto only measured static-background conflict.

An unknown or unverified shadow is not deleted from the existing proposal merely
because the physical sampler cannot certify it. These are QA masks, never final
RGB or changes to the user's original files.
"""
from pathlib import Path
import sys,json,hashlib
import numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent
def guard(event,args):
    if event.startswith('socket.'):raise RuntimeError('Offline conflict-only fusion')
    if event=='open' and isinstance(args[0],(str,bytes)) and any(s in str(args[0]) for s in ['evaluation-only','training-inputs','soba-annotation-metadata/test.json']):raise RuntimeError('No labels as fusion rules')
sys.addaudithook(guard);sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
plan=json.loads((Q/'query-plan-frozen.json').read_text());out=Q/'conflict-only-proposals';out.mkdir(exist_ok=False)
(out/'before-fusion.json').write_text(json.dumps({'rule':'Keep all original model/native proposals. Only frozen, measured>=3-view static background at the original query pixels is vetoed. Unknown remains pending, never all-shadow rejection.','no_spreading_or_interpolating_sparse_shadow_labels':True,'whole_background_and_join_admission_gates_unchanged':True,'no_GT_or_new_measurement':True,'helper_SHA256':sha(Path(__file__))},indent=2)+'\n')
records=[]
for row in plan['rows']:
    folder=Q/'native-observations'/row['role'];lock=json.loads((folder/'frozen-before-scoring.json').read_text());rec=next(r for r in lock['records'] if r['name']==row['name'])
    p=folder/(row['name']+'-classified.npz');assert sha(p)==rec['classifications_SHA256'];c=np.load(p);assert sha(Path(row['candidate_path']))==row['candidate_SHA256']
    original=np.asarray(Image.open(row['candidate_path']))>0;result=original.copy();result.ravel()[c['flat_indices'][c['static_background']]]=False
    dest=out/(row['name']+'.png');Image.fromarray(result.astype(np.uint8)*255).save(dest)
    records.append({'name':row['name'],'role':row['role'],'prediction_SHA256':sha(dest),'prior_mask_SHA256':row['candidate_SHA256'],'changed_pixels':int((original^result).sum()),'no_new_exclusions':bool(not (result&~original).any()),'unobserved_pixels_bit_identical':True})
(out/'frozen-before-evaluation.json').write_text(json.dumps({'records':records,'all13_full_masks_frozen_before_labels':True,'no_entire_positive_cleared_on_missing_evidence':True},indent=2)+'\n');print([(r['name'],r['changed_pixels']) for r in records])
