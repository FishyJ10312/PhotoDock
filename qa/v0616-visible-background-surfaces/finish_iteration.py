"""Seal failed real minimum without changing the runtime or its photo library."""
from pathlib import Path
import hashlib,json,os,re,sqlite3,sys,urllib.request
Q=Path(__file__).resolve().parent;W=Q.parents[1];PARENT=Q.parent/'v0615-native-background-context'
sys.path.insert(0,str(Q))
from verify_parent import verify

def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

preserved=json.loads((Q/'preservation-after.json').read_text())
assert preserved['same_as_before'] and preserved['runtime_matches_verified_B7']
assert preserved['readable_originals']==157 and preserved['historically_missing']==38
inputs=verify()
minimum=json.loads((Q/'real-minimum-converged/result.json').read_text())
assert minimum['input_contract']==inputs and minimum['input_contract_before_after_equal']
assert len(minimum['pairs'])==3 and all(r['qualified_original_domain_pixels']==0 for r in minimum['pairs'])
for folder,method_root in [('roles',Q/'tested-first-real'),('roles-converged',Q)]:
    bindings=json.loads((Q/folder/'method-and-roles-before-real.json').read_text())
    assert bindings['input_contract']==inputs
    assert all(sha(method_root/name)==expected for name,expected in bindings['method_sources_before_real_acceptance'].items())
    assert all(sha(Q/folder/name)==expected for name,expected in bindings['prepared_arrays'].items())
assert (Q/'roles/labels.npy').read_bytes()==(Q/'roles-converged/labels.npy').read_bytes()
controls=json.loads((Q/'controls-photometric-converged/result.json').read_text())
assert controls['all_passed'] and len(controls['cases'])==8
tests=(Q/'9-final-software-controls.log').read_text();assert 'Ran 9 tests' in tests and tests.rstrip().endswith('OK')
gap=json.loads((Q/'gap-audit-converged/result.json').read_text())
assert gap['input_contract']==inputs
assert len(gap['all_53_original_scopes_retained_and_rechecked'])==53
assert len(gap['all_26_fixed_windows_source_and_RGB_unchanged'])==26
assert gap['correspondence']['new_qualified_original_domain_pixels']==0
assert gap['source_purity']['existing_candidate_three_view_pixels']==43208
assert gap['source_purity']['independent_complete_shadow_truth_missing']
assert not gap['correspondence']['new_colour_sampling_or_reclassification_performed']
for key in 'ab':
    assert sha(Q/'gap-audit-converged'/(key+'-final-retains-prior.png'))==sha(PARENT/'complete-scene'/key/'after-whole-candidate-rejected.png')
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

docs=[]
for target,prefix_path in [(W/'README.md',Q/'README-prefix.md'),(W/'qa/morning-handoff.md',Q/'handoff-prefix.md')]:
    old,prefix=target.read_bytes(),prefix_path.read_bytes();assert not old.startswith(prefix)
    temp=target.with_name(target.name+'.qa0616-write');assert not temp.exists()
    temp.write_bytes(prefix+old);assert target.read_bytes()==old;os.replace(temp,target)
    assert target.read_bytes()[len(prefix):]==old
    docs.append({'path':str(target.relative_to(W)),'prior_bytes':len(old),'prior_sha256':hashlib.sha256(old).hexdigest(),'old_body_retained_byte_for_byte':True})
(Q/'documentation-preservation.json').write_text(json.dumps(docs,indent=2)+'\n')
checks=[(p.parent,p.read_text()) for p in Q.glob('*.md') if p.name not in ['README-prefix.md','handoff-prefix.md']]
checks += [(W,(Q/'README-prefix.md').read_text()),(W/'qa',(Q/'handoff-prefix.md').read_text())]
for base,value in checks:
    for target in re.findall(r'\]\(([^)]+)\)',value):
        if target.startswith(('https://','http://','#')) or '$' in target:continue
        assert (base/target.split('#')[0]).exists(),'missing result link: '+target
summary={'parent_QA0615_frozen_entries_unchanged':inputs['parent_frozen_entries'],
         'generated_control_cases':8,'distinct_software_controls':9,
         'real_pairs_predeclared':[[23,0],[23,22],[0,23]],
         'real_direct_bridge_minimum_failed':True,'all_possible_multihop_routes_tested':False,
         'original_scope_count':53,'fixed_window_count':26,'new_qualified_target_support_pixels':0,
         'new_RGB_or_mask_replay_performed':False,'new_complete_removal_adopted':False,
         'required_source23_candidate_three_view_pixels':43208,'independent_shadow_truth_missing':True,
         'readable_originals_full_SHA_preserved':157,'historical_missing_records_unchanged':38,
         'all_settings_11_business_tables_118_runtime_files_and_PID_unchanged':True,
         'runtime_updated':False,'receiver_paused':True,'pid':live['pid'],
         'training_new_model_inference_UI_hardware_NAS_packaging_publication':False}
(Q/'completion.json').write_text(json.dumps(summary,indent=2)+'\n')
assert verify()==inputs
files={}
for path in sorted(Q.rglob('*')):
    if not path.is_file() or '__pycache__' in path.parts or path.name in ['frozen-files.json','finish-iteration.log']:continue
    files[str(path.relative_to(W))]={'bytes':path.stat().st_size,'sha256':sha(path)}
for name in ['README.md','qa/morning-handoff.md']:
    path=W/name;files[name]={'bytes':path.stat().st_size,'sha256':sha(path)}
lock=Q/'frozen-files.json';assert not lock.exists()
lock.write_text(json.dumps({'scope':'QA0616 photometric controls passed; real minimum failed, no runtime adoption','files':files,
                            'runtime_updated':False,'complete_removal_passed':False},indent=2)+'\n')
print(json.dumps(dict(summary,frozen_entries=len(files)),indent=2))
