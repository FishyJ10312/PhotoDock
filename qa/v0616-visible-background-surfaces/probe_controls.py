"""Save every query and fail if light alone becomes camera motion or disappears."""
from pathlib import Path
import argparse, hashlib, json, sys
Q = Path(__file__).resolve().parent
sys.path.insert(0, str(Q.parent / 'v0615-native-background-context'))
import cv2
import numpy as np
from control_fixtures import fixtures
from pose_observations import measurements_at_frozen_pose
cv2.setNumThreads(1)
parser = argparse.ArgumentParser(); parser.add_argument('--method', choices=['legacy', 'photometric'], required=True)
parser.add_argument('--output', type=Path)
args = parser.parse_args()
if args.method == 'photometric':
    from photometric_observations import measurements_at_frozen_pose as method
else:
    method = measurements_at_frozen_pose
dest = args.output.resolve() if args.output else Q / ('controls-' + args.method)
assert dest.is_relative_to(Q)
dest.mkdir(exist_ok=False)
rows = []
for case in fixtures():
    ref, src = case['reference'], case['source']
    digests = [hashlib.sha256(a[k].tobytes()).hexdigest() for a in [ref, src] for k in ['gray', 'points', 'visible']]
    m, audit = method(ref, src)
    displacement = m['reverse_src'] - m['reverse_ref']
    reverse_error = np.linalg.norm(displacement - case['true_reference_to_source_translation'], axis=1)
    forward_error = np.linalg.norm(m['ref'] - m['src'] + case['true_reference_to_source_translation'], axis=1)
    error = np.maximum(forward_error, reverse_error)
    expected_visible = np.array([s not in ['reference_patch_unobservable', 'source_patch_unobservable'] for s in audit['query_status']])
    expected_count = int(expected_visible.sum()) if case['expectation'] == 'only_predeclared_visible' else len(ref['points'])
    if case['expectation'] == 'unobservable':
        passed = len(displacement) == 0
    else:
        passed = len(displacement) == expected_count and len(error) > 0 and error.max() <= .5
    assert digests == [hashlib.sha256(a[k].tobytes()).hexdigest() for a in [ref, src] for k in ['gray', 'points', 'visible']]
    record = {'case': case['name'], 'expected_visible_queries': expected_count,
              'measured': len(displacement), 'maximum_translation_error_px': float(error.max()) if len(error) else None,
              'median_measured_displacement': np.median(displacement, axis=0).tolist() if len(displacement) else None,
              'true_displacement': case['true_reference_to_source_translation'].tolist(),
              'all_positive_queries_retained': len(displacement) == expected_count,
              'status': audit, 'passed': bool(passed), 'not_real_photo_quality': True}
    np.savez(dest / (case['name'] + '.npz'), **m)
    rows.append(record); print(case['name'], 'queries', len(displacement), '/', expected_count, 'maxerr', record['maximum_translation_error_px'], 'passed', passed, flush=True)
(dest / 'result.json').write_text(json.dumps({'method': args.method, 'cases': rows, 'all_passed': all(r['passed'] for r in rows)}, indent=2) + '\n')
assert all(r['passed'] for r in rows), 'Native correspondence confuses photometric change, geometry, or known visibility'
