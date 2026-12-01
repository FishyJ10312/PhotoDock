"""Seal a finite negative study and preserve live photos/configuration."""
from pathlib import Path
import hashlib,json,os,re,sqlite3,sys,urllib.request
Q=Path(__file__).resolve().parent;W=Q.parents[1];PARENT=Q.parent/'v0616-visible-background-surfaces'
sys.path.insert(0,str(Q))
import numpy as np
from verify_inputs import verify,sha

preserved=json.loads((Q/'preservation-after.json').read_text())
assert preserved['same_as_before'] and preserved['runtime_matches_verified_B7']
assert preserved['readable_originals']==157 and preserved['historically_missing']==38
identity=verify();real=json.loads((Q/'real/result.json').read_text());audit=json.loads((Q/'final-audit/result.json').read_text())
assert identity==real['input_contract']==audit['input_contract']
assert real['all_six_declared_edges_measured'] and real['all_two_declared_paths_measured']
assert not real['budget_exhausted'] and real['seconds_real_compute']<=180
assert real['new_required_missing_geometry_pixels']==0 and not real['RGB_mask_replay_performed']
assert not np.load(Q/'real/candidate-geometry-scope.npy').any()
assert len(audit['all_original_53_scopes'])==53 and len(audit['all_original_26_windows'])==26
assert audit['qualified_new_geometry_target_pixels']==audit['qualified_new_colour_sampling_support_pixels']==0
assert not audit['complete_body_shadow_and_join_quality_passed']
for name,expected in audit['native_trace_payload_SHA256'].items():assert sha(Q/name)==expected
prepared=json.loads((Q/'prepared/bindings-before-real.json').read_text());assert prepared['input_contract']==identity
for name,expected in prepared['current_method_sha256'].items():assert sha(Q/'first-measurement-source'/name)==expected
for name,expected in prepared['frozen_parent_method_sha256'].items():assert sha(PARENT/name)==expected
for name,expected in prepared['prepared_arrays'].items():assert sha(Q/'prepared'/name)==expected
assert sha(Q/'protocol-before-real.json')==prepared['protocol_sha256']
for path in audit['finite_paths']:
    for row in path['components']:assert not row['certificate']['accepted_geometry']
for key in 'ab':
    assert sha(Q/'final-audit'/(key+'-final-retains-prior.png'))==sha(PARENT/'gap-audit-converged'/(key+'-final-retains-prior.png'))
tests=(Q/'9-final-path-controls.log').read_text();assert 'Ran 9 tests' in tests and tests.rstrip().endswith('OK')
assert sha(W/'data/settings.json')==preserved['settings_raw_sha']
db=sqlite3.connect('file:'+str(W/'data/library.sqlite3')+'?mode=ro',uri=True)
for table,expected in preserved['business_tables'].items():
    rows=[list(r) for r in db.execute('SELECT * FROM "'+table+'" ORDER BY rowid')]
    assert hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest()==expected
db.close()
runtime=json.loads((W/'qa/v0606-instance-surface/runtime-before.json').read_text())
assert len(runtime)==118 and all(sha(W/name)==expected for name,expected in runtime.items())
with urllib.request.urlopen('http://127.0.0.1:8765/api/desktop/status',timeout=8) as response:live=json.load(response)
assert live['pid']==preserved['pid'] and live['instance_id']==preserved['instance']
assert not live['status']['busy'] and not live['status']['receiver_running']
(Q/'final-status.json').write_text(json.dumps(live,indent=2)+'\n')

documentation=[]
for target,prefix_path in [(W/'README.md',Q/'README-prefix.md'),(W/'qa/morning-handoff.md',Q/'handoff-prefix.md')]:
    old,prefix=target.read_bytes(),prefix_path.read_bytes();assert not old.startswith(prefix)
    temp=target.with_name(target.name+'.qa0617-write');assert not temp.exists()
    temp.write_bytes(prefix+old);assert target.read_bytes()==old;os.replace(temp,target)
    assert target.read_bytes()[len(prefix):]==old
    documentation.append({'path':str(target.relative_to(W)),'prior_bytes':len(old),'prior_sha256':hashlib.sha256(old).hexdigest(),'old_body_retained_byte_for_byte':True})
(Q/'documentation-preservation.json').write_text(json.dumps(documentation,indent=2)+'\n')
checks=[(p.parent,p.read_text()) for p in Q.glob('*.md') if p.name not in ['README-prefix.md','handoff-prefix.md']]
checks += [(W,(Q/'README-prefix.md').read_text()),(W/'qa',(Q/'handoff-prefix.md').read_text())]
for base,value in checks:
    for target in re.findall(r'\]\(([^)]+)\)',value):
        if target.startswith(('https://','http://','#')) or '$' in target:continue
        assert (base/target.split('#')[0]).exists(),'missing evidence link: '+target
summary={'parent_QA0616_frozen_entries_unchanged':identity['parent_QA0616_frozen_entries'],
         'inherited_parent_and_original_inputs_unchanged':True,'finite_real_edges':6,'finite_real_paths':2,
         'real_compute_seconds':real['seconds_real_compute'],'real_compute_budget_seconds':180,
         'real_peak_MiB':real['peak_MiB'],'bounded_serial_branch_stopped_without_expanding_search':True,
         'native_closure_not_inverse_matrix_proof':True,'postcheck_no_new_matching_or_fit':True,
         'qualified_new_target_geometry_pixels':0,'qualified_new_sampling_pixels':0,'RGB_mask_replay_performed':False,
         'new_complete_removal_adopted':False,'original_scopes':53,'fixed_windows':26,'distinct_software_controls':9,
         'readable_originals_full_SHA_preserved':157,'historical_missing_records_unchanged':38,
         'settings_11_business_tables_118_runtime_files_PID_unchanged':True,
         'runtime_updated':False,'pid':live['pid'],'receiver_paused':True,
         'basic_beta_suggestion_not_scope_reduction_or_publication_approval':True,
         'new_data_or_different_method_evidence':'EVIDENCE-NEEDED.md',
         'UI_hardware_NAS_packaging_publication_training_or_new_neural_inference':False}
(Q/'completion.json').write_text(json.dumps(summary,indent=2)+'\n')
assert verify()==identity
entries={}
for path in sorted(Q.rglob('*')):
    if not path.is_file() or '__pycache__' in path.parts or path.name in ['frozen-files.json','finish-iteration.log']:continue
    entries[str(path.relative_to(W))]={'bytes':path.stat().st_size,'sha256':sha(path)}
for name in ['README.md','qa/morning-handoff.md']:
    path=W/name;entries[name]={'bytes':path.stat().st_size,'sha256':sha(path)}
lock=Q/'frozen-files.json';assert not lock.exists()
lock.write_text(json.dumps({'scope':'QA0617 finite intermediate-frame bridge falsified; no RGB or runtime adoption','files':entries,
                            'runtime_updated':False,'complete_removal_passed':False},indent=2)+'\n')
print(json.dumps(dict(summary,frozen_entries=len(entries)),indent=2))
