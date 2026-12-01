"""Seal an isolated negative-quality result without replacing the live app."""
from pathlib import Path
import hashlib, json, os, re, sqlite3, sys, urllib.request
Q = Path(__file__).resolve().parent; W = Q.parents[1]
PRIOR = Q.parent / 'v0614-stable-geometry'; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(PRIOR), str(OLD), str(W)]
from verified_inputs import verify_scene, sha

preserved = json.loads((Q / 'preservation-after.json').read_text())
assert preserved['same_as_before'] and preserved['runtime_matches_verified_B7']
assert preserved['readable_originals'] == 157 and preserved['historically_missing'] == 38
previous = json.loads((PRIOR / 'frozen-files.json').read_text())['files']
for name, row in previous.items():
    data = (W / name).read_bytes()
    if name in ['README.md', 'qa/morning-handoff.md']:
        data = data[-row['bytes']:]
    assert len(data) == row['bytes'] and hashlib.sha256(data).hexdigest() == row['sha256'], 'frozen QA0614 changed: ' + name
for key in 'ab':
    current = verify_scene(key, compiled=True)
    assert current == json.loads((Q / 'complete-scene' / ('input-contract-' + key + '.json')).read_text())
assert sha(W / 'data/settings.json') == preserved['settings_raw_sha']
db = sqlite3.connect('file:' + str(W / 'data/library.sqlite3') + '?mode=ro', uri=True)
for table, expected in preserved['business_tables'].items():
    rows = [list(r) for r in db.execute('SELECT * FROM "' + table + '" ORDER BY rowid')]
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    assert digest == expected
db.close()
runtime = json.loads((W / 'qa/v0606-instance-surface/runtime-before.json').read_text())
assert len(runtime) == 118 and all(sha(W / name) == expected for name, expected in runtime.items())
with urllib.request.urlopen('http://127.0.0.1:8765/api/desktop/status', timeout=8) as response:
    live = json.load(response)
assert live['pid'] == preserved['pid'] and live['instance_id'] == preserved['instance']
assert not live['status']['busy'] and not live['status']['receiver_running']
(Q / 'final-status.json').write_text(json.dumps(live, indent=2) + '\n')

graph = json.loads((Q / 'complete-scene/background-graph.json').read_text())
quality = json.loads((Q / 'complete-scene/result.json').read_text())
assert graph['new_connected_geometry_pixels'] == 0
assert quality['all_original_53_scopes_checked'] and len(quality['all_scope_rows']) == 53
assert len(quality['fixed_windows']) == 26 and quality['whole_geometry_scopes_passed'] == 0
assert not quality['complete_body_shadow_and_join_quality_passed']
assert all(s['final_RGB_changed_pixels'] == 0 and not s['new_body_or_shadow_quality_passed'] for s in quality['scenes'])
assert all(r['RGB_bit_exact'] and r['source_selection_unchanged'] for r in quality['fixed_windows'])
assert sum(r['scene'] == 'b' and r['window'] in ['continuous_water_plume', 'water_jets_right', 'left_water_existing_core', 'left_water_existing_expanded'] for r in quality['fixed_windows']) == 4
legacy = json.loads((Q / 'native-alias-legacy.json').read_text()); candidate = json.loads((Q / 'native-alias-candidate.json').read_text())
assert legacy['bidirectional_correspondence_error_px'] > 70 and candidate['bidirectional_correspondence_error_px'] < .5
assert legacy['frozen_reference_feature_id'] == candidate['frozen_reference_feature_id'] == 1278
assert candidate['input_fingerprint_before_after_equal'] and candidate['native_RGB_observation_arrays_unchanged']
tests = (Q / '17-controls-final.log').read_text()
assert 'Ran 17 tests' in tests and tests.rstrip().endswith('OK')

documentation = []
for target, prefix_path in [(W / 'README.md', Q / 'README-prefix.md'), (W / 'qa/morning-handoff.md', Q / 'handoff-prefix.md')]:
    old, prefix = target.read_bytes(), prefix_path.read_bytes()
    assert not old.startswith(prefix), 'already finalized; do not append twice'
    temp = target.with_name(target.name + '.qa0615-write'); assert not temp.exists()
    temp.write_bytes(prefix + old); assert target.read_bytes() == old
    os.replace(temp, target); assert target.read_bytes()[len(prefix):] == old
    documentation.append({'path': str(target.relative_to(W)), 'prior_bytes': len(old),
                          'prior_sha256': hashlib.sha256(old).hexdigest(), 'old_body_retained_byte_for_byte': True})
(Q / 'documentation-preservation.json').write_text(json.dumps(documentation, indent=2) + '\n')
checks = [(p.parent, p.read_text()) for p in Q.glob('*.md') if p.name not in ['README-prefix.md', 'handoff-prefix.md']]
checks += [(W, (Q / 'README-prefix.md').read_text()), (W / 'qa', (Q / 'handoff-prefix.md').read_text())]
for base, value in checks:
    for target in re.findall(r'\]\(([^)]+)\)', value):
        if target.startswith(('https://', 'http://', '#')) or '$' in target:
            continue
        assert (base / target.split('#')[0]).exists(), 'missing report link: ' + target
summary = {'prior_QA0614_frozen_files_unchanged': len(previous),
           'unit_controls_distinct': 17, 'real_alias_regressions_distinct': 1,
           'actual_alias_error_px_before': legacy['bidirectional_correspondence_error_px'],
           'actual_alias_error_px_after': candidate['bidirectional_correspondence_error_px'],
           'original_scopes_checked': 53, 'fixed_windows_checked': 26,
           'new_connected_geometry_pixels': 0, 'new_complete_removal_adopted': False,
           'original_body_and_shadow_quality_not_passed': True,
           'public_data_known_development_not_new_blind': True, 'model_training_or_new_inference': False,
           'originals_readable_full_SHA_checked': 157, 'historical_missing_records_unchanged': 38,
           'all_settings_11_business_tables_118_runtime_files_and_PID_unchanged': True,
           'runtime_updated': False, 'pid_unchanged': live['pid'], 'receiver_paused': True,
           'hardware_NAS_or_packaging_performed': False}
(Q / 'completion.json').write_text(json.dumps(summary, indent=2) + '\n')
bindings = {'original_A_B_inputs': {key: json.loads((Q / 'complete-scene' / ('input-contract-' + key + '.json')).read_text())['fingerprint'] for key in 'ab'},
            'methods': {p.name: sha(p) for p in sorted(Q.glob('*.py'))},
            'observation_arrays': {str(p.relative_to(Q)): sha(p) for folder in ['native-observations', 'balanced-observations'] for p in sorted((Q / folder).rglob('*')) if p.suffix in ['.npy', '.npz']}}
(Q / 'source-and-observation-bindings.json').write_text(json.dumps(bindings, indent=2) + '\n')
entries = {}
for path in sorted(Q.rglob('*')):
    if not path.is_file() or '__pycache__' in path.parts or path.name in ['frozen-files.json', 'finish-iteration.log']:
        continue
    entries[str(path.relative_to(W))] = {'bytes': path.stat().st_size, 'sha256': sha(path)}
for name in ['README.md', 'qa/morning-handoff.md']:
    path = W / name; entries[name] = {'bytes': path.stat().st_size, 'sha256': sha(path)}
lock = Q / 'frozen-files.json'; assert not lock.exists()
lock.write_text(json.dumps({'scope': 'QA0615 original real alias repaired; complete body-shadow removal still rejected',
                           'files': entries, 'runtime_updated': False, 'complete_removal_passed': False}, indent=2) + '\n')
print(json.dumps(dict(summary, frozen_entries=len(entries)), indent=2))
