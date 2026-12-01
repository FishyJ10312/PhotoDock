"""Pin the accepted exact-support research version and original-scene replay."""
from pathlib import Path
import hashlib, json
Q = Path(__file__).resolve().parent
def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()
names = ['geometry_selection.py', 'stable_support.py', 'sampling_transport.py']
review = json.loads((Q / 'review-input-v3/source-shas.json').read_text())
for name in names:
    assert sha(Q / name) == review[name]
files = [Q / name for name in names]
files.extend(p for p in (Q / 'exact-selection').rglob('*') if p.is_file())
path = Q / 'selection-frozen.json'; assert not path.exists()
path.write_text(json.dumps({'files': {str(p.relative_to(Q)): sha(p) for p in sorted(files)},
                            'same_original_source_geometry_and_complete_point_sets': True,
                            'complete_removal_accepted': False}, indent=2) + '\n')
print(len(files), 'frozen entries')
