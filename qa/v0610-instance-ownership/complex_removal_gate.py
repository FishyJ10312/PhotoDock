"""Quality gate for the complete-removal claim, separate from basic FTP Beta."""
from pathlib import Path
import json,hashlib
Q=Path(__file__).resolve().parent
full=json.loads((Q/'whole-instance-full-trajectory.json').read_text())
water=json.loads((Q/'whole-instance-repro.json').read_text())
shadow=json.loads((Q/'shadow-failure-summary.json').read_text())
reasons=[]
for row in full:
    result=row['results'][-1]
    if not result['original_gate_pass']:reasons.append({'scene':row['scene'],'failure':'original_two_code_whole_trajectory_join_bound','measured':result['maximum_common_source_step_codes']})
if not water['water_pass']:reasons.append({'failure':'water_source_preservation'})
for key,row in shadow.items():
    if row['qualified_complete_shadows']==0:reasons.append({'scene':key,'failure':'no_qualified_complete_real_shadow'})
truth_path=Q/'independent-full-subject-verification.json'
truth=json.loads(truth_path.read_text()) if truth_path.exists() else {}
outputs={key:hashlib.sha256((Q/'composed-whole'/key/'output.png').read_bytes()).hexdigest() for key in 'ab'}
if not (truth.get('complete_subjects_and_shadows_passed') is True and
        truth.get('evaluated_output_SHA256')==outputs and truth.get('annotation_provenance')):
    reasons.append({'failure':'independent_full_subject_and_shadow_truth_not_yet_validated'})
report={'scope':'complete cyclist/stroller and cast-shadow public-quality claim, not all basic import features','passed':not reasons,'failures':reasons,'sparse_miss_checks_not_substitute_for_complete_targets':True}
(Q/'complex-removal-gate.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
assert report['passed'],'Complete-removal quality is still not ready for release'
