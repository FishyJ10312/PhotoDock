"""Validate inputs and preserve history before freezing this real regression."""
from pathlib import Path
import ast,datetime,hashlib,json,re,sys,urllib.request
import numpy as np
from PIL import Image
Q=Path(__file__).resolve().parent;W=Q.parents[1]
sys.path[:0]=[str(W/'qa/v0614-stable-geometry'),str(W/'qa/v0613-shared-surfaces'),str(W)]
from verified_inputs import verify_scene
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
def js(p):return json.loads(Path(p).read_text())
def save(name,value):
 p=Q/name;assert not p.exists(),name;p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
def check_lock(p):
 rows=js(p)['files']
 for name,row in rows.items():
  data=(W/name).read_bytes()
  if row.get('future_prefixes_must_preserve_body_suffix'):data=data[-row['bytes']:]
  assert len(data)==row['bytes'] and hashlib.sha256(data).hexdigest()==row['sha256'],name
 return len(rows)

parent=W/'qa/v0624-independent-correspondence/frozen-files.json';assert check_lock(parent)==61
before=js(Q/'preservation-before.json');after=js(Q/'preservation-after.json')
assert after['same_as_before'] and all(after[k]==v for k,v in before.items())
assert after['readable_originals']==157 and after['historically_missing']==38
runtime=js(W/'qa/v0606-instance-surface/runtime-before.json');assert len(runtime)==118
assert all(sha(W/p)==v for p,v in runtime.items())
plan=js(Q/'fixed-plan-before-inference.json');pred=js(Q/'dense-first/all-predictions-frozen-before-evaluation.json')
assert pred['method_SHA256']==sha(Q/'run_native_dense.py') and pred['plan_SHA256']==sha(Q/'fixed-plan-before-inference.json')
assert len(pred['pairs'])==6 and len(plan['pairs'])==6
assert sha(plan['method']['checkpoint'])==plan['method']['checkpoint_SHA256']
for scene in plan['scenes'].values():
 for field in ['metadata','request']:assert sha(scene[field+'_path'])==scene[field+'_SHA256']
 for row in scene['frames'].values():
  assert sha(row['path'])==row['SHA256'] and sha(row['exclusion'])==row['exclusion_SHA256']
  for path,value in row['original_mask_inputs'].items():assert sha(path)==value
for row,expect in zip(pred['pairs'],plan['pairs']):
 assert row['id']==expect['id'] and len(row['records'])==2
 for record in row['records']:assert sha(Q/record['path'])==record['SHA256']
 assert sha(expect['observation_path'])==expect['observation_SHA256']
 for p,value in expect['original_observation_inputs'].items():assert sha(p)==value
challenges=js(Q/'observation-challenges-before-evaluation.json')
assert {s:verify_scene(s,compiled=True)['fingerprint'] for s in 'ab'}==challenges['prior_A_B_input_fingerprints']
for row in challenges['pairs']:
 for f in ['prior_cohort','query_status']:
  if f+'_path' in row:assert sha(row[f+'_path'])==row[f+'_SHA256']
assert sha(challenges['content_roles_path'])==challenges['content_roles_SHA256']
assert sha(challenges['windows_path'])==challenges['windows_SHA256'] and challenges['windows_count']==26
fix=js(Q/'measurement-harness-correction.json')
assert sha(Q/'dense_evidence.py')==fix['fixed_helper_SHA256']
assert sha(Q/'evaluate_real.py')==fix['fixed_evaluator_SHA256']
assert sha(Q/'failed-first/dense_evidence.py')==fix['original_helper_SHA256']
assert sha(Q/'failed-first/evaluate_real.py')==fix['original_evaluator_SHA256']
roles=js(Q/'role-membership-correction.json')
assert roles['first_full_evaluation_SHA256']==sha(Q/'real-corrected-evaluation/result.json')
assert roles['canonical_result_SHA256']==sha(Q/'real-corrected-evaluation/canonical-result.json')
result=js(Q/'real-corrected-evaluation/canonical-result.json');first=js(Q/'real-corrected-evaluation/result.json')
assert sum(r['all_original_observations'] for r in result['pairs'])==32880
assert sum(r['low_cycle_but_observation_error_gt_0_5'] for r in result['pairs'])==277
assert not any(r['all_observation_gate'] for r in result['pairs']) and result['full_removal_or_release_pass'] is False
for old,new in zip(first['pairs'],result['pairs']):
 assert {k:v for k,v in old.items() if k!='roles'}=={k:v for k,v in new.items() if k!='roles'}
 assert sha(new['whole_original_domain']['required_input_path'])==new['whole_original_domain']['required_input_SHA256']
 if new['id'] in ['b-23-00','b-23-22']:
  obs=np.load(Q/'real-corrected-evaluation'/(new['id']+'-observations.npz'));ids=obs['reference_indices']
  label=np.load(Q/'real-corrected-evaluation'/(new['id']+'-canonical-role-labels.npy'))
  ch=next(r for r in challenges['pairs'] if r['id']==new['id'])
  for rid,rr in ch['roles'].items():assert np.array_equal(label==int(rid),np.isin(ids,rr['all_predeclared_query_ids']))
for p in Q.glob('*.py'):ast.parse(p.read_text())

oldimgs=js(Q/'comparisons/fixed-window-records.json')['records']
newimgs=js(Q/'comparisons-corrected/fixed-window-records.json')['records']
for old,new in zip(oldimgs,newimgs):
 assert {k:v for k,v in old.items() if k!='path'}=={k:v for k,v in new.items() if k!='path'}
 a=Image.open(Q/old['path']);b=Image.open(Q/new['path']);assert a.size==b.size
 height=old['box'][3]-old['box'][1]
 assert a.crop((0,25,a.width,height+25)).tobytes()==b.crop((0,25,b.width,height+25)).tobytes()
save('visualization-correction.json',{'initial_label_overlap_and_water_caption_clipping_preserved':True,
 'native_photo_panels_all5_bit_equal':True,'all_numbers_and_same_fixed_windows_unchanged':True,
 'final_chart':'comparisons-corrected/all-six-real-comparison-final.png'})

links=[]
for name in ['RESULTS.md','NEXT-STAGE.md','REPLAY.md','DATA-SCOPE.md']:
 p=Q/name
 for target in re.findall(r'\]\(([^)]+)\)',p.read_text()):
  if target.startswith(('http://','https://','#')):continue
  assert (p.parent/target).exists(),target;links.append(target)
with urllib.request.urlopen('http://127.0.0.1:8765/api/desktop/status',timeout=8) as r:live=json.load(r)
status={'UTC':datetime.datetime.now(datetime.timezone.utc).isoformat(),'pid':live['pid'],'instance_id':live['instance_id'],
 'idle':not live['status']['busy'],'receiver_paused':not live['status']['receiver_running'],
 'version_from_unchanged_verified118_runtime_files':'0.4.62/B7','no_runtime_update':True}
assert status['pid']==after['pid'] and status['instance_id']==after['instance'] and status['idle'] and status['receiver_paused']
save('runtime-final-status.json',status)

summary=('2026-11-18：**QA0625固定实拍否定直接密集光流作为清除背景，未更新B7**。'
 '同原A4K骑行停车／B1080婴儿车喷泉，各固定三来源、6对12方向全原生推理，预测先冻结再评分。'
 '32,880条原独立传统观测不删；骑行0→12均差0.2561→0.1886px，但B三对均退步，277条回环合格却与观测冲突，'
 '非物理GT误差声明。固定婴儿车窗口可见背景被扭成轮架腿脚；来源遮罩不命中不能证明背景，参考端检查已拒绝大部分。'
 '三份暂未冲突建议A27,935/B9,127不等于干净来源，实际新授权0、完整清除仍FAIL；不重跑全部24帧或称流水拖影通过。'
 '原53范围/26窗/主图0/笔画/原矩阵保持，五窗100%几何诊断另存。'
 '评测路径、窄矩阵浮点标志、角色按原ID归属及图注修复，首失败/源码/全部预测保留，无重推理或调门。'
 '12向184.58s不含加载、RSS742.48MiB/MPS驱动采样1180.34MiB，非应用内存改善。'
 '157原片全SHA/38历史失联/195资产/11表设置草稿星级/118运行文件及QA0624的61冻结项保持，仍0.4.62/B7/同实例/FTP暂停。'
 '无训练/新下载/私人RGB/部署/硬件；停止直接前景光流取背景路径，下项先验证可见背景锚点的分层运动，不重试旧阈值。')
docs={}
for name,base in [('README.md','qa/'),('qa/morning-handoff.md','')]:
 p=W/name;old=p.read_bytes();tail=(f'[六对实拍与全部风险]({base}v0625-real-dense-correspondence/RESULTS.md) · '
  f'[后续范围]({base}v0625-real-dense-correspondence/NEXT-STAGE.md)。')
 prefix=(summary+tail+'\n\n---\n\n').encode();assert p.read_bytes()==old;p.write_bytes(prefix+old)
 assert p.read_bytes().endswith(old)
 docs[name]={'original_bytes':len(old),'original_SHA256':hashlib.sha256(old).hexdigest(),'new_prefix_bytes':len(prefix),'original_suffix_preserved':True}
save('documentation-preservation.json',docs);assert check_lock(parent)==61
save('verification.json',{'old_QA0624_frozen_entries_unchanged':61,'full_A_B_input_fingerprints_preserved':True,
 'six_pairs_twelve_predictions_method_checkpoint_and_observation_SHA_verified':True,
 'no_input_or_threshold_changes_after_first_predictions':True,'all32880observations_and277conflicts_retained':True,
 'old_unresolved_and_unmatched_roles_original_IDs_preserved':True,'canonical_roles_all_nonrole_metrics_equal_first_full_run':True,
 'six_whole_observation_gates_failed_not_hidden':True,'five_native_photo_panels_unchanged_by_caption_fixes':True,
 'generated_contract_controls':5,'actual5196point_projection_red_then_green_preserved':True,
 '157originals_complete_SHA_path_size_settings11tables_and_runtime118equal':True,
 'same_idle_paused_live_instance':True,'local_doc_links':len(links),'no_final_removal_or_release_pass':True})
save('completion.json',{'UTC':datetime.datetime.now(datetime.timezone.utc).isoformat(),
 'completed_this_round':'six fixed native real flow tests with independent observation challenges and explicit failed whole-admission decision',
 'algorithm_iteration_complete_full_project_not_complete':True,'complete_removal_pass':False,'runtime_updated':False,
 'model_trained':False,'background_sources_actually_authorized':0,
 'direct_foreground_flow_as_hidden_background_mapping_path_rejected':True,
 'next':'finite visible-background-layer hypothesis control with moving foreground in every frame; preserve all original data and old stopped paths'})
files={}
for p in sorted(Q.rglob('*')):
 if not p.is_file() or '__pycache__' in p.parts or p.name=='frozen-files.json':continue
 files[str(p.relative_to(W))]={'bytes':p.stat().st_size,'sha256':sha(p)}
for name in docs:
 p=W/name;files[name]={'bytes':p.stat().st_size,'sha256':sha(p),'future_prefixes_must_preserve_body_suffix':True}
save('frozen-files.json',{'scope':'QA0625 fixed real correspondence evaluation finished, direct mapping rejected, complete removal still unqualified, app unchanged','files':files})
assert check_lock(Q/'frozen-files.json')==len(files)
print(json.dumps({'frozen_files':len(files),'prior61_frozen_preserved':True,'pairs':6,'directions':12,
 'observations':32880,'low_cycle_conflicts':277,'new_background_sources_authorized':0,
 '157originals_and_user_state_preserved':True,'runtime_updated':False,'complete_removal_pass':False},indent=2))
