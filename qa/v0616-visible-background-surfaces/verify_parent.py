"""Mandatory read-only identity check for all retained public observations."""
from pathlib import Path
import hashlib, json, sys
Q = Path(__file__).resolve().parent; W = Q.parents[1]
PARENT = Q.parent / 'v0615-native-background-context'
sys.path[:0] = [str(Q.parent / 'v0614-stable-geometry'), str(Q.parent / 'v0613-shared-surfaces'), str(W)]
from verified_inputs import verify_scene


def verify():
    files = json.loads((PARENT / 'frozen-files.json').read_text())['files']
    for name, row in files.items():
        path = W / name
        if name in ['README.md', 'qa/morning-handoff.md']:
            data = path.read_bytes()[-row['bytes']:]
            digest = hashlib.sha256(data).hexdigest()
            assert len(data) == row['bytes']
        else:
            h = hashlib.sha256()
            with path.open('rb') as f:
                for block in iter(lambda: f.read(1024 * 1024), b''):
                    h.update(block)
            digest = h.hexdigest()
        assert digest == row['sha256'], 'retained QA0615 changed: ' + name
    return {'parent_frozen_entries': len(files),
            'original_A_B_fingerprints': {k: verify_scene(k, compiled=True)['fingerprint'] for k in 'ab'}}
