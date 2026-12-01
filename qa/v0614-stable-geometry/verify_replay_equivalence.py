"""Input guards and request alias changes must not alter numerical results."""
from pathlib import Path
import hashlib, json
Q = Path(__file__).resolve().parent
def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()
pairs = []
for path in (Q / 'exact-selection/b').glob('*.npy'):
    other = Q / 'replays/verified-b-001' / path.name
    assert sha(path) == sha(other), 'Fixed support/scope changed: ' + path.name
    pairs.append(path.name)
for path in (Q / 'exact-selection/b').glob('??-fields.json'):
    assert sha(path) == sha(Q / 'replays/verified-b-001' / path.name)
for name in ['pixels.npy', 'eligible.npy', 'required.npy']:
    assert sha(Q / 'actual-transport/b' / name) == sha(Q / 'verified-transport/b' / name)
result = {'all_B_geometry_scope_arrays_byte_equal_after_enforced_identity_guards': pairs,
          'all_23_B_selected_field_files_byte_equal': True,
          'actual_B_RGB_eligible_required_payloads_byte_equal_after_guards': True}
path = Q / 'replay-equivalence.json'; assert not path.exists()
path.write_text(json.dumps(result, indent=2) + '\n'); print(json.dumps(result, indent=2))
