"""Actual unchanged B23->B0 repeated-architecture correspondence regression."""
from pathlib import Path
import argparse, hashlib, json, sys
Q = Path(__file__).resolve().parent; W = Q.parents[1]
sys.path[:0] = [str(Q), str(Q.parent / 'v0614-stable-geometry'), str(Q.parent / 'v0613-shared-surfaces'), str(W)]
import cv2
import numpy as np
from shared_surfaces import measurements
from pose_observations import measurements_at_frozen_pose
from verified_inputs import verify_scene

parser = argparse.ArgumentParser(); parser.add_argument('--mode', choices=['legacy', 'candidate'], required=True)
args = parser.parse_args(); cv2.setNumThreads(1)
inputs = verify_scene('b', compiled=True)
def load(i):
    with np.load(Q / 'balanced-observations/full' / f'{i:02d}.npz') as a:
        return {k: a[k] for k in a.files}
ref, src = load(23), load(0)
def digest(a):
    h = hashlib.sha256()
    for k in sorted(a):
        h.update(k.encode()); h.update(a[k].tobytes())
    return h.hexdigest()
initial = [digest(ref), digest(src)]
method = measurements if args.mode == 'legacy' else measurements_at_frozen_pose
m, audit = method(ref, src)
ids = np.flatnonzero(m['reference_indices'] == 1278)
assert len(ids) == 1, 'Frozen real query cannot be silently deleted to pass'
i = ids[0]
error = float(max(np.linalg.norm(m['src'][i] - m['ref'][i]), np.linalg.norm(m['reverse_src'][i] - m['reverse_ref'][i])))
record = {'mode': args.mode, 'source': 0, 'verification_reference': 23, 'output_main_unchanged': 0,
          'frozen_reference_feature_id': 1278, 'reference_anchor': m['reverse_ref'][i].tolist(),
          'measured_source': m['reverse_src'][i].tolist(), 'measured_reference': m['ref'][i].tolist(),
          'bidirectional_correspondence_error_px': error, 'native_measured_cycle_px': float(m['cycles'][i]),
          'query_not_removed': True, 'native_RGB_observation_arrays_unchanged': initial == [digest(ref), digest(src)],
          'input_fingerprint_before_after_equal': inputs == verify_scene('b', compiled=True),
          'not_full_surface_or_clean_colour_or_removal_quality': True}
target = Q / ('native-alias-' + args.mode + '.json'); assert not target.exists()
target.write_text(json.dumps(record, indent=2) + '\n'); print(json.dumps(record, indent=2), flush=True)
assert record['native_RGB_observation_arrays_unchanged'] and record['input_fingerprint_before_after_equal']
assert error <= .5, 'Actual repeated-architecture patch matched the wrong camera location'
