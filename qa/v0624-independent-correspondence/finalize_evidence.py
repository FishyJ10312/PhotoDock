"""Freeze this finite research iteration without modifying product or user data."""
from pathlib import Path
import ast, datetime, hashlib, json, re, urllib.request
import numpy as np

Q=Path(__file__).resolve().parent; W=Q.parents[1]
sha=lambda b:hashlib.sha256(b).hexdigest()
def put(name,value):
    p=Q/name; assert not p.exists(),name
    p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
def jsonfile(p):return json.loads(p.read_text())
def frozen_check(lock):
    rows=jsonfile(lock)['files']
    for name,row in rows.items():
        b=(W/name).read_bytes()
        if row.get('future_prefixes_must_preserve_body_suffix'):
            b=b[-row['bytes']:]
        assert len(b)==row['bytes'] and sha(b)==row['sha256'],name
    return len(rows)

old_lock=W/'qa/v0623-native-photometric/frozen-files.json'
old_count=frozen_check(old_lock);assert old_count==190
before=jsonfile(Q/'preservation-before.json');after=jsonfile(Q/'preservation-after.json')
assert after['same_as_before'] and all(after[k]==v for k,v in before.items())
manifest=jsonfile(W/'qa/v0606-instance-surface/runtime-before.json')
assert len(manifest)==118
assert all(sha((W/name).read_bytes())==value for name,value in manifest.items())
header=jsonfile(Q/'sample-header-before-predictions.json')
for row in header['images']:
    assert sha((Q/row['path']).read_bytes())==row['SHA256']
download=jsonfile(Q/'public-data/spring-first-pair/download-manifest.json')
assert len(download['records'])==3 and download['network_bytes']<=32*1024**2
for row in download['records']:
    b=(Q/row['path']).read_bytes(); assert sha(b)==row['SHA256'] and len(b)==row['bytes']
    assert not (Q/row['path']).stat().st_mode&0o222
model=jsonfile(Q/'weight-download.json')
assert sha((Q/'weights/raft_large_C_T_V2-1bb1363a.pth').read_bytes())==model['SHA256']
assert model['SHA256'].startswith('1bb1363a')
frozen=jsonfile(Q/'dense-flow-first/frozen-predictions-before-GT.json')
assert sha((Q/'native_tiled_flow.py').read_bytes())==frozen['source_SHA256']
assert len(frozen['records'])==2
for row in frozen['records']:
    p=Q/'dense-flow-first'/row['path'];assert sha(p.read_bytes())==row['SHA256']
    with np.load(p) as a:
        assert a['flow'].shape==(1080,1920,2) and np.isfinite(a['flow']).all()
        assert a['owner'].min()==0 and a['owner'].max()==39
baseline=jsonfile(Q/'existing-alignment-before-fit.json')
for name,value in baseline['source_files'].items():assert sha((W/name).read_bytes())==value
for name,value in baseline['same_fixed_images'].items():assert sha((Q/'public-data/spring-first-pair/frames'/name).read_bytes())==value
bfreeze=jsonfile(Q/'existing-alignment-frozen-before-GT.json')
assert sha((Q/'existing-alignment-forward.npz').read_bytes())==bfreeze['SHA256']
measured=jsonfile(Q/'spring-first-evaluation.json')
assert measured['cycle_le_0_3_supported']['GT_error_gt_0_5']==4664
assert measured['automatic_background_admission_safe'] is False
assert measured['official_style_min4']['pixels']==2073555
controls=jsonfile(Q/'four-sample-controls-first.json');assert len(controls['rows'])==4
for p in Q.glob('*.py'):ast.parse(p.read_text())

docs={}
summary=('2026-11-18：**QA0624转用新密集特征对应，独立渲染控制有几何收益，未更新B7**。'
    '固定Spring首对1920×1080，官方四相位位移不平均／不除2；原生分块RAFT C_T_V2预训练推理，无新训练。'
    '同图全幅现用B7对齐平均1.0673→0.0670px，≤0.5px21.48%→99.40%，但最大6.7684→8.8671px，'
    '仍4,664个回环≤0.3而真值>0.5的错误点；不把往返一致当正确，无自动背景取样资格。'
    '两方向推理／落盘18.55s不含加载，RSS508.52MiB、MPS驱动采样1180.33MiB，非应用／4K内存改善。'
    '这是渲染几何控制，非骑行／婴儿车完整清除实拍，原完整0.5/0.3/三来源/2码门保持。'
    '公开输入3份CRC/SHA只读、许可CC BY4.0；HD1K获取／不确定性未核实，Spring maps首次TLS失败保留。'
    'QA0623路径保持停止，190冻结项／157原片全SHA／38历史失联／195资产／11表设置草稿星级／118运行文件保持；'
    '仍0.4.62/B7/同实例/FTP暂停，无部署／私人RGB／硬件。')
for name,linkbase in [('README.md','qa/'),('qa/morning-handoff.md','')]:
    p=W/name; old=p.read_bytes()
    links=(f'[同条件比较、风险和范围]({linkbase}v0624-independent-correspondence/RESULTS.md) · '
        f'[后续范围]({linkbase}v0624-independent-correspondence/NEXT-STAGE.md)。')
    prefix=(summary+links+'\n\n---\n\n').encode()
    # Compare once more immediately before a reversible prefix-only edit.
    assert p.read_bytes()==old
    p.write_bytes(prefix+old)
    assert p.read_bytes().endswith(old)
    docs[name]={'original_bytes':len(old),'original_SHA256':sha(old),'new_prefix_bytes':len(prefix),'original_suffix_preserved':True}
put('documentation-preservation.json',docs)
assert frozen_check(old_lock)==old_count

with urllib.request.urlopen('http://127.0.0.1:8765/api/desktop/status',timeout=8) as response:
    live=json.load(response)
status={'checked_UTC':datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'pid':live['pid'],'instance_id':live['instance_id'],'idle':not live['status']['busy'],
    'receiver_paused':not live['status']['receiver_running'],'runtime_files':118,
    'runtime_source_matches_verified_B7':True,'no_runtime_update_or_restart':True}
assert status['pid']==after['pid'] and status['instance_id']==after['instance']
assert status['idle'] and status['receiver_paused']
put('runtime-final-status.json',status)

checked_links=[]
for p in [Q/'RESULTS.md',Q/'NEXT-STAGE.md',Q/'REPLAY.md',Q/'DATA-ATTRIBUTION.md']:
    for target in re.findall(r'\]\(([^)]+)\)',p.read_text()):
        if target.startswith(('https://','http://','#')):continue
        assert (p.parent/target).exists(),target
        checked_links.append(str((p.parent/target).relative_to(W)))
put('verification.json',{
    'previous_QA0623_frozen_entries_unchanged':old_count,
    'history_suffix_preserved':True,'public_data_and_model_full_SHA_verified':True,
    'method_source_and_both_predictions_frozen_SHA_verified':True,
    'existing_B7_comparison_source_and_prediction_SHA_verified':True,
    'four_metric_contract_controls_passed':4,'local_document_links_checked':len(checked_links),
    'whole_native_grid_and_bad_tails_preserved':True,'retained_low_cycle_wrong_GT_points':4664,
    '157_originals_full_SHA_path_size_and_all11business_tables_equal':True,
    'runtime118files_unchanged_and_same_idle_paused_instance':True,
    'rendered_evidence_not_real_photo_removal_or_model_training':True,
    'complete_removal_and_background_admission_still_unqualified':True,
})
put('completion.json',{'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'completed_iteration':'new native tiled pretrained dense flow with independent four-phase rendered GT and actual B7 geometry comparison',
    'first_pair_consumed_known_regression_after_first_score':True,
    'complete_body_shadow_removal_or_release_pass':False,'safe_automatic_background_admission':False,
    'new_model_training':False,'runtime_updated':False,'QA0623_path_remains_stopped':True,
    'next_scope':'independent correctness and actual body-shadow-free source evidence before fixed real-frame sampling',
})
rows={}
for p in sorted(Q.rglob('*')):
    if not p.is_file() or 'decoder-libs' in p.parts or '__pycache__' in p.parts or p.name=='frozen-files.json':continue
    b=p.read_bytes();rows[str(p.relative_to(W))]={'bytes':len(b),'sha256':sha(b)}
for name in docs:
    b=(W/name).read_bytes();rows[name]={'bytes':len(b),'sha256':sha(b),'future_prefixes_must_preserve_body_suffix':True}
put('frozen-files.json',{'scope':'QA0624 independent rendered correspondence candidate; complete removal unqualified; app unchanged','files':rows})
assert frozen_check(Q/'frozen-files.json')==len(rows)
print(json.dumps({'frozen_entries':len(rows),'prior190entries_preserved':True,'current157originals_unchanged':True,
    'actual_B7_mean_px':jsonfile(Q/'existing-versus-dense-first.json')['existing_B7_min4']['mean'],
    'new_mean_px':measured['official_style_min4']['mean'],'false_consistent':4664,
    'runtime_updated':False,'complete_removal_pass':False},indent=2))
