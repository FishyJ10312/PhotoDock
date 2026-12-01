"""Freeze the old decision against all original points, before selector work."""
from pathlib import Path
import hashlib, json, sys
Q = Path(__file__).resolve().parent; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(OLD)]
import numpy as np
from shared_surfaces import apply
rows = []
for key, index in [('a', 23), ('b', 5), ('b', 6), ('b', 7), ('b', 21), ('b', 22)]:
    path = OLD / 'probe' / key / f'{index:02d}-fields.json'
    row = json.loads(path.read_text()); measured = np.load(OLD / 'probe' / key / f'{index:02d}-measurements.npz')
    for plane, model in enumerate(row['fields'].get('models', [])):
        held = np.asarray(model['holdout_indices'], int); discovery = np.asarray(model['discovery_indices'], int)
        def metrics(indices, forward, reverse):
            if not len(indices):
                return None
            a = np.linalg.norm(apply(forward, measured['src'][indices]) - measured['ref'][indices], axis=1)
            b = np.linalg.norm(apply(reverse, measured['reverse_ref'][indices]) - measured['reverse_src'][indices], axis=1)
            error = np.maximum(a, b)
            return {'points': len(indices), 'maximum_bidirectional_px': float(error.max()),
                    'RMSE': float(np.sqrt((error * error).mean()))}
        original = metrics(held, np.eye(3), np.eye(3))
        candidate = metrics(held, model['matrix'], model['reverse'])
        rows.append({'scene': key, 'source': index, 'plane': plane,
                     'frozen_fields_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                     'holdout_indices': held.tolist(), 'original_holdout': original,
                     'candidate_holdout': candidate,
                     'original_discovery': metrics(discovery, np.eye(3), np.eye(3)),
                     'candidate_discovery': metrics(discovery, model['matrix'], model['reverse']),
                     'old_candidate_accepted': model['accepted'], 'old_reason': model['reason']})
path = Q / 'initial-frozen-regressions.json'
if not path.exists():
    path.write_text(json.dumps(rows, indent=2) + '\n')
else:
    assert json.loads(path.read_text()) == rows
main = next(r for r in rows if r['scene'] == 'a' and r['source'] == 23 and r['plane'] == 0)
print(json.dumps(main, indent=2), flush=True)
assert main['original_holdout']['maximum_bidirectional_px'] <= .5
assert main['old_candidate_accepted'], 'QA0613 discards original qualifying A23 correspondence after fitting a worse residual'
