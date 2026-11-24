"""Preserve historical evidence, append handoff, and freeze current results."""
from pathlib import Path
import hashlib, json, os, re, sqlite3, subprocess, urllib.request
from verified_inputs import verify_scene, sha
Q = Path(__file__).resolve().parent; W = Q.parents[1]
preserved = json.loads((Q / 'preservation-after.json').read_text()); assert preserved['same_as_before']
source_lock = json.loads((Q.parent / 'v0613-shared-surfaces/frozen-files.json').read_text())['files']
for name, record in source_lock.items():
    if name in ['README.md', 'qa/morning-handoff.md']:
        data = (W / name).read_bytes()
        assert hashlib.sha256(data[-record['bytes']:]).hexdigest() == record['sha256']
    else:
        assert sha(W / name) == record['sha256'], 'QA0613 frozen evidence changed: ' + name
for key in 'ab':
    current = verify_scene(key, compiled=True)
    assert current == json.loads((Q / ('input-contract-' + key + '.json')).read_text())
after_settings = sha(W / 'data/settings.json'); assert after_settings == preserved['settings_raw_sha']
db = sqlite3.connect('file:' + str(W / 'data/library.sqlite3') + '?mode=ro', uri=True)
for table, expected in preserved['business_tables'].items():
    rows = [list(r) for r in db.execute('SELECT * FROM "' + table + '" ORDER BY rowid')]
    actual = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    assert actual == expected, 'Live business state changed; do not overwrite it'
db.close()
runtime = json.loads((W / 'qa/v0606-instance-surface/runtime-before.json').read_text())
assert all(sha(W / name) == expected for name, expected in runtime.items())
with urllib.request.urlopen('http://127.0.0.1:8765/api/desktop/status', timeout=8) as response:
    live = json.load(response)
assert live['pid'] == preserved['pid'] and live['instance_id'] == preserved['instance']
assert not live['status']['receiver_running'] and not live['status']['busy']
(Q / 'final-status.json').write_text(json.dumps(live, indent=2) + '\n')

docs = []
previous_docs_path = Q / 'documentation-preservation.json'
previous_docs = json.loads(previous_docs_path.read_text()) if previous_docs_path.exists() else []
for target, addition in [(W / 'README.md', Q / 'README-prefix.md'), (W / 'qa/morning-handoff.md', Q / 'handoff-prefix.md')]:
    old = target.read_bytes(); prefix = addition.read_bytes()
    if old.startswith(prefix):
        row = next(r for r in previous_docs if r['path'] == str(target.relative_to(W)))
        assert len(old[len(prefix):]) == row['prior_bytes']
        assert hashlib.sha256(old[len(prefix):]).hexdigest() == row['prior_sha256']
        docs.append(row)
        continue
    temp = target.with_name(target.name + '.qa0614-write'); assert not temp.exists()
    temp.write_bytes(prefix + old); assert target.read_bytes() == old
    os.replace(temp, target); assert target.read_bytes()[len(prefix):] == old
    docs.append({'path': str(target.relative_to(W)), 'prior_bytes': len(old),
                 'prior_sha256': hashlib.sha256(old).hexdigest(), 'old_body_retained_byte_for_byte': True})
if previous_docs_path.exists():
    assert previous_docs == docs
else:
    previous_docs_path.write_text(json.dumps(docs, indent=2) + '\n')

diffs = []
for before, after in [('review-input/geometry_selection.py', 'geometry_selection.py'),
                      ('review-input/stable_support.py', 'stable_support.py'),
                      ('review-input/sampling_transport.py', 'sampling_transport.py'),
                      ('review-input-v3/native_replay.py', 'native_replay.py'),
                      ('review-input-v4/evaluate_actual_sampling.py', 'evaluate_actual_sampling.py')]:
    result = subprocess.run(['diff', '-u', str(Q / before), str(Q / after)], capture_output=True, text=True)
    assert result.returncode in [0, 1]; diffs.append(result.stdout)
for name in ['verified_inputs.py', 'completion_contract.py']:
    result = subprocess.run(['diff', '-u', '/dev/null', str(Q / name)], capture_output=True, text=True)
    assert result.returncode == 1; diffs.append(result.stdout)
(Q / 'reviews/implementation-diff.patch').write_text('\n'.join(diffs))
checks = [(p.parent, p.read_text()) for p in Q.glob('*.md') if p.name not in ['README-prefix.md', 'handoff-prefix.md']]
checks += [(W, (Q / 'README-prefix.md').read_text()), (W / 'qa', (Q / 'handoff-prefix.md').read_text())]
for base, text in checks:
    for target in re.findall(r'\]\(([^)]+)\)', text):
        if target.startswith(('https://', 'http://', '#')) or '$' in target:
            continue
        assert (base / target.split('#')[0]).exists(), 'Missing report link: ' + target
first = json.loads((Q / 'final-sampling/result.json').read_text())
assert not first['accepted'] and first['whole_scope_colour_and_joint_passes'] == 0
assert first['final_RGB_bit_exact_prior_actual_export']
summary = {'prior_QA0613_evidence_untouched_and_documentation_appended_only': True,
           'originals_full_SHA_preservation_record': 'preservation-after.json',
           'settings_all_11_business_tables_and_118_runtime_files_still_unchanged': True,
           'independent_reviews_closed_implementation_findings_not_real_quality': True,
           'tests_distinct': 22, 'independent_generated_first_scenes': 2,
           'real_B_complete_scope_passes': 0, 'runtime_updated': False,
           'pid_unchanged': live['pid'], 'receiver_paused': True,
           'next_evidence_task': 'B23 required background:33136 missing geometry,3024 missing three-view groups'}
(Q / 'completion.json').write_text(json.dumps(summary, indent=2) + '\n')
entries = {}
for path in sorted(Q.rglob('*')):
    if not path.is_file() or '__pycache__' in path.parts or path.name in ['frozen-files.json', 'finish-iteration-final.log']:
        continue
    row = {'bytes': path.stat().st_size, 'sha256': sha(path)}
    if path.is_symlink():
        row['read_only_fixture_symlink_target'] = os.readlink(path)
    entries[str(path.relative_to(W))] = row
for name in ['README.md', 'qa/morning-handoff.md']:
    path = W / name; entries[name] = {'bytes': path.stat().st_size, 'sha256': sha(path)}
lock = Q / 'frozen-files.json'; assert not lock.exists()
lock.write_text(json.dumps({'scope': 'QA0614 completed research; all first failures retained; no runtime adoption',
                            'files': entries, 'runtime_updated': False, 'complete_removal_passed': False}, indent=2) + '\n')
print(json.dumps(dict(summary, frozen_entries=len(entries)), indent=2))
