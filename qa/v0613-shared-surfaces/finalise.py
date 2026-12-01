"""Freeze this isolated iteration and recheck current production identity."""
from pathlib import Path
import hashlib, json, urllib.request
Q = Path(__file__).resolve().parent; W = Q.parents[1]
def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()
preserved = json.loads((Q / 'preservation-after.json').read_text())
assert preserved['same_as_before'] and preserved['runtime_matches_verified_B7']
for row in json.loads((Q / 'documentation-preservation.json').read_text()):
    data = (W / row['path']).read_bytes()
    assert hashlib.sha256(data[-row['prior_bytes']:]).hexdigest() == row['prior_sha256']
protocol = json.loads((Q / 'independent-protocol-before-images.json').read_text())
assert sha(Q / 'shared_surfaces.py') == protocol['method_source_sha256']
first = json.loads((Q / 'public-first-result/frozen-result.json').read_text())
assert not first['accepted'] and first['output_equals_baseline']
assert sha(Q / 'public-first-result/output.png') == first['output_sha256']
for key in 'ab':
    assert json.loads((Q / 'probe' / key / 'result.json').read_text())['entire_scopes_covered'] == 0
with urllib.request.urlopen('http://127.0.0.1:8765/api/desktop/status', timeout=8) as response:
    live = json.load(response)
assert live['pid'] == preserved['pid'] and live['instance_id'] == preserved['instance']
assert not live['status']['receiver_running']
for name in ['active_transfers', 'active_compositions', 'active_imports', 'active_scans', 'other_workers', 'registered_workers']:
    assert live['status'][name] == 0
(Q / 'final-status.json').write_text(json.dumps(live, indent=2) + '\n')
files = [p for p in Q.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.name not in ['frozen-files.json', 'finalise.log']]
files += [W / 'README.md', W / 'qa/morning-handoff.md']
records = {str(p.relative_to(W)): {'bytes': p.stat().st_size, 'sha256': sha(p)} for p in sorted(files)}
frozen = Q / 'frozen-files.json'; assert not frozen.exists()
frozen.write_text(json.dumps({'scope': 'QA0613 shared-surface research, first failures retained, no runtime adoption',
    'complete_removal_passed': False, 'runtime_updated': False,
    'files': records, 'bytecode_and_this_self_manifest_excluded': True}, indent=2) + '\n')
print(json.dumps({'frozen_files': len(records), 'bytes': sum(r['bytes'] for r in records.values()),
                  'production_pid_unchanged': live['pid'], 'receiver_paused': True,
                  'originals_settings_drafts_ratings_runtime_preserved': True,
                  'first_independent_failure_preserved': True,
                  'complete_removal_passed': False, 'runtime_updated': False}, indent=2))
