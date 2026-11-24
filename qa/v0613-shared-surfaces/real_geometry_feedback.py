"""Red/green for the fixed B21 geometric subproblem, never removal quality."""
from pathlib import Path
import argparse, json, sys
Q = Path(__file__).resolve().parent; sys.path[:0] = [str(Q)]
import numpy as np
from shared_surfaces import apply
parser = argparse.ArgumentParser(); parser.add_argument('--mode', choices=['before', 'after'], required=True)
mode = parser.parse_args().mode
row = json.loads((Q / 'probe/b/21-fields.json').read_text())
model = row['fields']['models'][0]; assert model['accepted']
m = np.load(Q / 'probe/b/21-measurements.npz'); ids = np.asarray(model['holdout_indices'])
matrix = np.eye(3) if mode == 'before' else np.asarray(model['matrix'])
reverse = np.eye(3) if mode == 'before' else np.asarray(model['reverse'])
forward = np.linalg.norm(apply(matrix, m['src'][ids]) - m['ref'][ids], axis=1)
back = np.linalg.norm(apply(reverse, m['reverse_ref'][ids]) - m['reverse_src'][ids], axis=1)
maximum = float(max(forward.max(), back.max()))
report = {'mode': mode, 'scene': 'b', 'source': 21, 'same_entire_spatial_holdout_points': len(ids),
          'maximum_bidirectional_error_px': maximum, 'original_gate_px': .5,
          'passes_geometric_subproblem': maximum <= .5,
          'complete_subject_or_shadow_removal_not_certified': True}
print(json.dumps(report, indent=2), flush=True)
assert maximum <= .5, 'fixed B21 surface exceeds original half-pixel geometric gate'
