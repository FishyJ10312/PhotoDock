"""A running script or aggregate IoU gain never certifies complete removal."""
from pathlib import Path
import json
Q=Path(__file__).resolve().parent
structure=json.loads((Q/'strict-structure-qualification.json').read_text())
shadow=json.loads((Q/'shadow-fixed-independent-first-evaluation.json').read_text())
protect=json.loads((Q/'shadow-fixed-protection-first-evaluation.json').read_text())
water=json.loads((Q/'known-water-first-evaluation.json').read_text())
checks={'every_frame_and_instance_no_body_thin_lower_or_background_trade':all(c['frame_and_instance_no_trade_passed'] for c in structure['cases'].values()),
    'whole_annotated_visible_subjects_complete':all(c['strict_whole_visible_FG_complete'] for c in structure['cases'].values()),
    'independent_positive_shadow_complete_without_extra_background':shadow['strict_complete_shadow_and_no_background_overexclusion_passed'],
    'fixed_parking_and_water_windows_not_newly_excluded':protect['no_background_or_dynamic_water_safety_passed'],
    'known_water_subject_no_per_frame_regression':not water['frames_with_more_visible_FG_missed'],
    'final_clean_RGB_and_background_visibility_demonstrated':False}
passed=all(checks.values());p=Q/'quality-gate-first.json';assert not p.exists()
p.write_text(json.dumps({'checks':checks,'passed':passed,'candidate_adopted':False,'runtime_updated':False,
    'first_failures_and_full_removal_goal_preserved':True},indent=2)+'\n')
print(json.dumps(checks,indent=2));print('PASS' if passed else 'FAIL: keep existing runtime; full subject/shadow removal remains incomplete')
raise SystemExit(0 if passed else 2)
