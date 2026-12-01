"""Finalize the completed experiment, explicitly retain unmet user quality goals."""
from pathlib import Path
import json,hashlib,ast,re,urllib.request
Q=Path(__file__).resolve().parent;W=Q.parents[1]
def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  for block in iter(lambda:f.read(1048576),b''):h.update(block)
 return h.hexdigest()
def read(name):return json.loads((Q/name).read_text())
def save(name,value):
 p=Q/name;assert not p.exists(),name;p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
def main():
 assert not (Q/'completion.json').exists()
 for p in Q.glob('*.py'):ast.parse(p.read_text())
 for f,digest in read('holdout-evaluation-lock.json')['files'].items():assert sha(Q/f)==digest,f
 results={}
 for name in ['native-development-evaluation.json','crop-memory-development-evaluation.json','native-holdout-evaluation.json','crop-memory-holdout-evaluation.json']:
  data=read(name)
  assert all(not r['component_adoption_gate'] for r in data['sequences'].values())
  results[name]={seq:{k:v for k,v in r.items() if not k.endswith('rows')} for seq,r in data['sequences'].items()}
 for mode in ['native','crop-memory']:
  for seq in ['stroller','bike-packing','scooter-black']:
   folder=Q/'predictions'/mode/seq;frozen=json.loads((folder/'frozen-predictions.json').read_text());assert len(frozen['predictions'])==24
   for r in frozen['predictions']:assert sha(folder/f"{r['index']:05d}.png")==r['prediction_sha256']
 for split in ['development','holdout','supplement']:
  data=read(f'shadow-{split}-evaluation.json');results[f'shadow-{split}']=data
 assert results['shadow-development']['methods']['consensus']['hard_shadow_TP']==0
 for key in ['shadow-holdout','shadow-supplement']:
  assert all(r['hard_shadow_TP']==r['hard_shadow_FN']==0 for r in results[key]['methods'].values())
 control=read('reference-counterexample-first.json')['rows']
 assert control['single_bright_outlier']['baseline']['TP']==0
 assert control['single_bright_outlier']['candidate']=={'TP':178,'FP':0,'count':178}
 log=(Q/'candidate-shadow-regressions.log').read_text();assert 'Ran 20 tests' in log and log.rstrip().endswith('OK')
 before,after=read('preservation-before.json'),read('preservation-after.json')
 assert after['same_as_before'] and all(after[k]==v for k,v in before.items())
 assert after['readable_originals']==43 and after['historically_missing']==152 and after['asset_count']==195
 assert len(after['business_tables'])==11 and after['runtime_matches_verified_B7']
 available=read('original-availability.json')['groups'];assert available=={'readable_now':43,'unavailable_other_paths':38,'unavailable_on_absent_volume':114}
 prior=json.loads((W/'qa/v0619-public-data-feasibility/frozen-files.json').read_text());checked=0
 for name,record in prior['files'].items():
  p=W/name
  if name in ['README.md','qa/morning-handoff.md']:
   body=p.read_bytes();assert len(body)>=record['bytes'];assert hashlib.sha256(body[-record['bytes']:]).hexdigest()==record['sha256']
  else:assert p.stat().st_size==record['bytes'] and sha(p)==record['sha256'],name
  checked+=1
 with urllib.request.urlopen('http://127.0.0.1:8765/api/desktop/status',timeout=8) as r:status=json.load(r)
 assert status['pid']==after['pid'] and status['instance_id']==after['instance'] and status['version']=='0.4.62'
 assert not status['status']['busy'] and not status['status']['receiver_running']
 save('runtime-final-status.json',status)
 links=[]
 for p in Q.glob('*.md'):
  for match in re.finditer(r'!?\[[^\]]*\]\(([^)]+)\)',p.read_text()):
   target=match[1].strip('<>')
   if '://' in target or target.startswith('#'):continue
   candidate=Path(target) if target.startswith('/') else p.parent/target.split('#')[0]
   assert candidate.exists(),(p.name,target);links.append([p.name,target])
 save('verification.json',{'first_results_and_method_identities_verified':True,'prior_QA0619_entries_unchanged':checked,
  'local_links_verified':len(links),'reference_regression_controls':4,'related_shadow_software_tests':20,
  'results':results,'no_quality_success_from_zero_hard_shadow_positives':True,'only43_currently_readable_private_originals_hashed':True})
 prefix='2026-11-17：**QA0620完成分割／时序与硬影组件开发和首次留出实测，候选仍未过关，未更新B7**。DAVIS stroller/bike-packing开发、scooter-black来源留出各24原生帧，后续GT只评分；原生外观和主体尺度两候选总分局部改善却伤薄边或背景，均拒绝。留出主体尺度IoU95.75→96.90%，薄边77.16→74.72%，不冒称轮脚清净。busStation硬影仍0/1430；backdoor六帧和copyMachine预登记24帧均无50正例，硬影独立覆盖未完成，0/0不通过。三观测参考修复生成亮斑反例0→178、FP0，20相关回归通过，但无实拍收益。旧A/B不调参；全部首失败保持，原完整目标/旧门不变。T7蓝本轮开始已离线：43原片全SHA保持、114离线/38历史失联，195记录/设置/星级/草稿11表/118运行文件保持，仍0.4.62/B7/FTP暂停。[实拍前后、算法与失败](qa/v0620-component-validation/RESULTS.md) · [下一项](qa/v0620-component-validation/NEXT-STAGE.md)。\n\n---\n\n'
 entries=[]
 for name in ['README.md','qa/morning-handoff.md']:
  p=W/name;old=p.read_bytes()
  addition=prefix if name=='README.md' else prefix.replace('(qa/v0620-', '(v0620-')
  tmp=p.with_name(p.name+'.qa0620.tmp');assert not tmp.exists();tmp.write_bytes(addition.encode()+old);tmp.replace(p)
  assert p.read_bytes().endswith(old)
  entries.append({'path':name,'old_body_SHA256':hashlib.sha256(old).hexdigest(),'old_body_bytes':len(old),'retained_as_suffix':True})
 save('documentation-preservation.json',entries)
 save('completion.json',{'component_iteration_complete':True,'user_full_removal_goal_complete':False,
  'DAVIS_development_and_source_holdout_compared':True,'hard_shadow_development_compared':True,
  'independent_hard_shadow_positive_coverage_complete':False,'first_zero_positive_cases_retained':True,
  'two_structural_DAVIS_candidates_and_two_shadow_candidates_preserved':True,
  'actual_reference_selection_bug_fixed_in_candidate_generated_case_only':True,
  'runtime_updated_or_public_release':False,'model_training_or_private_RGB_inputs':False,
  'readable_originals_full_SHA_unchanged':43,'offline_originals_not_verifiable':114,'historical_missing_unchanged':38,
  'settings_ratings_drafts_asset_paths_and118_runtime_files_unchanged':True,
  'next':'object/part memory and qualified shadow positives; do not retune old A/B or reuse now-known holdouts as blind'})
 files={str(p.relative_to(W)):{'bytes':p.stat().st_size,'sha256':sha(p)} for p in sorted(Q.rglob('*')) if p.is_file() and '__pycache__' not in p.parts and p.name not in ['frozen-files.json','finalize-first.log']}
 for name in ['README.md','qa/morning-handoff.md']:
  p=W/name;files[name]={'bytes':p.stat().st_size,'sha256':sha(p),'future_prefixes_must_preserve_body_suffix':True}
 save('frozen-files.json',{'scope':'QA0620 component experiment complete; full quality goals explicitly unmet','files':files,'runtime_updated':False})
 print('COMPLETE',len(files),'files frozen; all quality candidates rejected; hard-shadow holdout positives absent; B7 preserved',flush=True)
if __name__=='__main__':main()
