"""Verify final visible-background experiment and preserve user/runtime state."""
from pathlib import Path
import ast,datetime,hashlib,json,re,sqlite3,sys,urllib.request
import numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path[:0]=[str(W/'qa/v0614-stable-geometry'),str(W/'qa/v0613-shared-surfaces'),str(W)]
from verified_inputs import verify_scene
def sha(p):
 with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def js(p):return json.loads(Path(p).read_text())
def save(name,value):
 p=Q/name;assert not p.exists(),name;p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
def check_lock(p):
 rows=js(p)['files']
 for name,row in rows.items():
  path=W/name
  if row.get('future_prefixes_must_preserve_body_suffix'):
   b=path.read_bytes()[-row['bytes']:];digest=hashlib.sha256(b).hexdigest();size=len(b)
  else:digest=sha(path);size=path.stat().st_size
  assert digest==row['sha256'] and size==row['bytes'],name
 return len(rows)

parent=W/'qa/v0625-real-dense-correspondence/frozen-files.json';assert check_lock(parent)==121
before=js(Q/'preservation-before.json');after=js(Q/'preservation-after.json')
assert after['same_as_before'] and all(after[k]==v for k,v in before.items())
assert after['readable_originals']==157 and after['historically_missing']==38
runtime=js(W/'qa/v0606-instance-surface/runtime-before.json');assert len(runtime)==118
assert all(sha(W/name)==value for name,value in runtime.items())
plan=js(Q/'real-observations/frozen-background-observations-before-fit.json')
assert {s:verify_scene(s,compiled=True)['fingerprint'] for s in 'ab'}==plan['input_fingerprints']
models=js(Q/'layers-exclusive/all-models-frozen-before-evaluation.json')
assert models['method_SHA256']==sha(Q/'background_layers.py')
assert models['cache_method_SHA256']==sha(Q/'mesh_cache.py') and models['compiled_map_SHA256']==sha(Q/'compiled_background_map.py')
assert len(models['records'])==47
for row in models['records']:
 assert sha(row['new_observations_path'])==row['new_observations_SHA256']
 actual=Q/'layers-exclusive'/row['id']/'frozen-reservation.npz';original=Q/'layers-final'/row['id']/'frozen-reservation.npz'
 assert sha(actual)==row['reservation_SHA256']
 with np.load(actual) as a,np.load(original) as b:
  for key in a.files:assert np.array_equal(a[key],b[key])
 for item in row['files']:
  assert sha(Q/item['path'])==item['SHA256']
  members=[i for model in item['summary']['layers'] for i in model['mesh_anchor_indices']]
  assert len(members)==len(set(members))
for scene in plan['scenes'].values():
 assert sha(scene['meta_path'])==scene['meta_SHA256'] and sha(scene['request_path'])==scene['request_SHA256']
 assert sha(scene['unknown_shadow_path'])==scene['unknown_shadow_SHA256']
 for row in scene['rows']:
  assert sha(row['RGB'])==row['RGB_SHA256'] and sha(row['native_exclusions'])==row['native_exclusions_SHA256']
  assert sha(row['observation'])==row['observation_SHA256']
  for name,value in row['original_mask_inputs'].items():assert sha(name)==value
balanced=js(Q/'balanced-background/frozen-before-final-fit.json')
for row in balanced['records']:assert sha(row['observation'])==row['observation_SHA256']
regression=js(Q/'v6-frozen-control-regression.json');assert regression['method_SHA256']==sha(Q/'background_layers.py')
assert regression['max_code_disagreement_with_same_frozen_control']==0
geometry=js(Q/'geometry-exclusive/result.json');trial=js(Q/'real-rgb-trial/result.json')
assert len(geometry['records'])==47 and geometry['old_held_exact_overlaps_total']==0
assert sum(r['new_all']['requested'] for r in geometry['records'])==46512
assert sum(r['old_held_count'] for r in geometry['records'])==15770
assert geometry['qualified_conditional_layers']==0 and geometry['all_scene_observation_gates_passed']==0
assert trial['full_original_scopes']==53 and all(s['complete_body_shadow_removal_pass'] is False for s in trial['scenes'])
scope_keys=[]
for scene in trial['scenes']:
 s=scene['scene'];old=js(W/'qa/v0613-shared-surfaces/probe'/s/'all-original-scope-coverage.json')
 assert len(old)==len(scene['scopes'])
 for row in scene['scopes']:
  assert any(r['source']==row['source'] and r['world_box']==row['world_box'] and r['pixels']==row['pixels'] for r in old)
  assert row['whole_cleanup_accepted'] is False
  scope_keys.append((s,row['source'],tuple(row['world_box']),row['pixels']))
 orig=W/'qa/v0610-instance-ownership/composed-whole'/s/'output.png'
 assert sha(orig)==scene['actual_prior_final_SHA256']
 assert np.array_equal(np.asarray(Image.open(orig).convert('RGB')),np.asarray(Image.open(Q/'real-rgb-trial'/s/'final-keeps-prior.png')))
 water=np.load(plan['scenes'][s]['water_policy_path']);x,y,r,b=plan['scenes'][s]['box'];domain=np.load(W/'qa/v0614-stable-geometry/exact-selection'/s/'domain.npy');mask=water[y:b,x:r]&domain
 a=np.asarray(Image.open(Q/'real-rgb-trial'/s/'camera-only-before.png'));c=np.asarray(Image.open(Q/'real-rgb-trial'/s/'background-layers-proposal-REJECTED.png'))
 assert np.array_equal(a[mask],c[mask])
 assert all(v['water_observed_RGB_equal_frozen_camera'] for v in scene['source_records'])
assert len(scope_keys)==53 and len(set(scope_keys))==53
windows=js(Q/'comparisons/all26-fixed-window-records.json')['records'];assert len(windows)==26
oldwindows=js(W/'qa/v0610-instance-ownership/whole-instance-candidate-fixed-windows.json')
assert [(r['scene'],r['window'],r['box']) for r in windows]==[(r['scene'],r['window'],r['box']) for r in oldwindows]
for row in windows:assert (Q/row['path']).exists() and row['native_display_scale']==1
stencil=js(Q/'comparisons/stencil-before-after-audit.json')
assert stencil['full_pixels']==50700 and stencil['new_mapping_supported']==20713 and stencil['new_mapping_unknown']==29987
assert stencil['new_nonpositive_J_on_defined_support']==0 and stencil['full_window_success'] is False
maximum=js(Q/'join-maximum-eligibility-audit.json')
assert all(not r['maximum_has_three_source_reference'] for r in maximum['rows'] if r['scene']=='a')
assert all(r['maximum_has_three_source_reference'] for r in maximum['rows'] if r['scene']=='b')
assert all(not s['whole_join']['accepted'] for s in trial['scenes'])
for p in Q.rglob('*.py'):ast.parse(p.read_text())

# Cheap fresh state check, in addition to the recorded full original SHA pass.
assert sha(W/'data/settings.json')==after['settings_raw_sha']
db=sqlite3.connect('file:'+str(W/'data/library.sqlite3')+'?mode=ro',uri=True)
def fp(v):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':')).encode()).hexdigest()
for t,expected in after['business_tables'].items():
 actual=fp([list(r) for r in db.execute('SELECT * FROM "'+t+'" ORDER BY rowid')]);assert actual==expected,t
db.close()
with urllib.request.urlopen('http://127.0.0.1:8765/api/desktop/status',timeout=8) as response:live=json.load(response)
status={'UTC':datetime.datetime.now(datetime.timezone.utc).isoformat(),'pid':live['pid'],'instance_id':live['instance_id'],
 'idle':not live['status']['busy'],'receiver_paused':not live['status']['receiver_running'],'runtime':'0.4.62/B7 verified118files unchanged','no_runtime_update':True}
assert status['pid']==after['pid'] and status['instance_id']==after['instance'] and status['idle'] and status['receiver_paused']
save('runtime-final-status.json',status)
links=[]
for name in ['RESULTS.md','NEXT-STAGE.md','DATA-SCOPE.md','REPLAY.md']:
 for target in re.findall(r'\]\(([^)]+)\)',(Q/name).read_text()):
  if target.startswith(('http://','https://','#')):continue
  assert (Q/target).exists(),target;links.append(target)

prefix=('2026-11-18：**QA0626可见背景分层网格与全组RGB试验完成，完整清除仍FAIL，未更新B7**。'
 '背景锚点驱动仿射运动层＋连续正则网格，不读人物光流；锚点唯一归属、局部兼容衔接与网格/采样同源，控制完整31500px取样0码，非实拍／训练提升。'
 '原A/B各24帧、主图0、笔画／矩阵／保留要求、53完整目标和26窗保持；47配对全原生估计，空间旧留出不拟合，46512条旧观察含15770留出、精确重合0，仍同图回归非物理GT。'
 '同固定B23整窗50700px支持20713、未知29987；已定义支持处无折叠但整窗仍失败，不把未知当成功。'
 '实际24帧RGB同条件对照：A缺三来源边23184→35411退步，31码仅一来源诊断不能当画质分；B最坏有三来源49.32→44.49码仍超2且缺边197→230。'
 '候选覆盖A843867/B112121不等于真无影来源，完整层资格0、53目标清除验收0；885?WATER_PLACEHOLDER。'
 'RGB阶段A58.32/B11.93s、RSS1711.61MiB，非应用内存降幅。全部首失败／方法版本保留；无训练/新依赖/私人RGB/部署/硬件。'
 '157原片全SHA/38历史失联/195资产/设置星级草稿11表/118运行文件及QA0625的121冻结项保持，仍0.4.62/B7/同实例/FTP暂停。')
prefix=prefix.replace('885?WATER_PLACEHOLDER','B域8860流水像素前后逐码相同，各原帧水域观测未形变；两组原研究最终像素保持')
docs={}
for name,base in [('README.md','qa/'),('qa/morning-handoff.md','')]:
 p=W/name;old=p.read_bytes();tail=f'[完整实拍、控制和失败]({base}v0626-visible-background-layers/RESULTS.md) · [下一项]({base}v0626-visible-background-layers/NEXT-STAGE.md)。'
 data=(prefix+tail+'\n\n---\n\n').encode();assert p.read_bytes()==old;p.write_bytes(data+old)
 assert p.read_bytes().endswith(old);docs[name]={'old_bytes':len(old),'old_SHA256':hashlib.sha256(old).hexdigest(),'new_prefix_bytes':len(data),'old_suffix_preserved':True}
save('documentation-preservation.json',docs);assert check_lock(parent)==121
save('verification.json',{'prior_QA0625_frozen_entries_preserved':121,'native_A_B_full_input_contract_preserved':True,
 'same53_original_full_scope_identities_and26windows':True,'all47_final_model_evidence_and_reservation_SHA_verified':True,
 'physical_knot_indices_exclusive':True,'frozen_control_complete_target_still0codes':True,
 'old_observations':46512,'old_spatial_holdout':15770,'exact_training_overlaps':0,
 'full_fixed_stencil_unknown29987_retained_and_test_still_red':True,'complete_cleanup_passes':0,
 'all24source_RGB_and_full_joins_measured':True,'A_incomplete_reference_maximum_not_promoted_to_quality':True,
 'B_whole_join_and_shared_source_failures_retained':True,'all8860waterpixels_before_after_equal':True,
 'all_original_final_research_pixels_unchanged':True,'157originals_SHA_path_size_settings11tables_runtime118equal':True,
 'same_live_idle_paused_instance':True,'local_doc_links_checked':len(links),'no_training_or_deployment':True})
save('completion.json',{'UTC':datetime.datetime.now(datetime.timezone.utc).isoformat(),
 'this_iteration_completed':'visible-background motion layer mesh implementation, conditional controls, all fixed real frames/scopes and fair before-after evaluation',
 'full_project_complete':False,'complete_body_wheels_frame_shadow_removal_pass':False,'runtime_updated':False,
 'real_background_coverage_and_source_continuity_still_insufficient':True,
 'next':'preserve qualified original geometry; audit original erroneous correspondence evidence; obtain actual background visibility and continuous clean source sets without blur'})
files={}
for p in sorted(Q.rglob('*')):
 if not p.is_file() or '__pycache__' in p.parts or p.name=='frozen-files.json':continue
 files[str(p.relative_to(W))]={'bytes':p.stat().st_size,'sha256':sha(p)}
for name in docs:
 p=W/name;files[name]={'bytes':p.stat().st_size,'sha256':sha(p),'future_prefixes_must_preserve_body_suffix':True}
save('frozen-files.json',{'scope':'QA0626 visible-background meshes finished; real complete cleanup rejected, app/originals unchanged','files':files})
assert check_lock(Q/'frozen-files.json')==len(files)
print(json.dumps({'frozen_entries':len(files),'prior121preserved':True,'all24frames_per_scene':True,'all53scopes26windows':True,
 'old_observations':46512,'held':15770,'new_full_cleanup_passes':0,'water_code_changes':0,
 '157originals_and_state_preserved':True,'runtime_updated':False},indent=2))
