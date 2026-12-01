"""Seal the finite data investigation; no media decoding or runtime mutation."""
from pathlib import Path
import hashlib
import json
import re
import urllib.request

Q = Path(__file__).resolve().parent
W = Q.parents[1]


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def read(name):
    return json.loads((Q / name).read_text())


def save(name, data):
    path = Q / name
    assert not path.exists(), f'First evidence already exists: {name}'
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')


def main():
    assert not (Q / 'completion.json').exists()
    protocol = read('protocol-before-source-images.json')
    download = read('sample/download-manifest.json')
    local = read('local-evidence/result.json')
    seal = read('local-evidence/sealed-development-evidence.json')
    assert protocol['candidate_families'] == ['CDNet 2014', 'DAVIS 2017', 'ViSha']
    assert download['protocol_SHA256'] == sha(Q / 'protocol-before-source-images.json')
    assert download['downloader_SHA256'] == sha(Q / 'fetch_small_sample.py')
    assert download['pairs'] == 8 and not download['full_archive_downloaded']
    assert download['transferred_bytes'] < protocol['media_network_budget_bytes']
    assert download['elapsed_seconds'] < protocol['max_wall_seconds_download']
    for record in download['records']:
        assert sha(Q / record['path']) == record['SHA256']
    assert local['native_shape_hw'] == [240, 360]
    assert local['selected_xyxy'] == [32, 128, 96, 192]
    assert local['eligible_pixel_count'] == local['native_coordinate_records'] == 81
    assert local['reserved_pairs_decoded'] == 0
    assert local['new_removal_or_alignment_solver_calls'] == local['model_inference_or_training_calls'] == 0
    assert not local['geometry_or_physical_plane_correspondence_certified']
    assert not local['soft_shadow_free_background_certified']
    assert seal['audit_source_SHA256'] == sha(Q / 'audit_local_evidence.py')
    for name, record in seal['files'].items():
        path = Q / 'local-evidence' / name
        assert path.stat().st_size == record['bytes'] and sha(path) == record['SHA256']
    witnesses = read('local-evidence/native-coordinate-witnesses.json')['records']
    assert len(witnesses) == 81
    assert all(len(row['hard_shadow_frames']) >= 1 and len(row['dataset_static_frames']) >= 3 for row in witnesses)

    prior = json.loads((W / 'qa/v0617-finite-background-bridges/frozen-files.json').read_text())
    prior_results = []
    for name, record in prior['files'].items():
        path = W / name
        if name in ('README.md', 'qa/morning-handoff.md'):
            data = path.read_bytes()
            assert len(data) >= record['bytes']
            assert sha_bytes(data[-record['bytes']:]) == record['sha256'], 'Old documentation body changed'
        else:
            assert path.stat().st_size == record['bytes'] and sha(path) == record['sha256'], 'Old failure evidence changed'
        prior_results.append(name)
    save('prior-evidence-audit.json', {'QA0617_frozen_entries_unchanged': len(prior_results),
                                      'old_documentation_body_retained': True,
                                      'no_old_A_B_tuning_or_new_source_RGB_or_masks_written': True})

    before, after = read('preservation-before.json'), read('preservation-after.json')
    assert after['same_as_before'] and all(after[k] == v for k, v in before.items())
    assert after['runtime_matches_verified_B7'] and after['readable_originals'] == 157
    assert after['historically_missing'] == 38 and after['asset_count'] == 195
    assert len(after['business_tables']) == 11
    with urllib.request.urlopen('http://127.0.0.1:8765/api/desktop/status', timeout=8) as response:
        status = json.load(response)
    assert status['version'] == '0.4.62' and status['pid'] == after['pid']
    assert status['instance_id'] == after['instance']
    assert not status['status']['busy'] and not status['status']['receiver_running']
    save('runtime-final-status.json', status)

    links = []
    for path in sorted(Q.glob('*.md')):
        for match in re.finditer(r'!?\[[^\]]*\]\(([^)]+)\)', path.read_text()):
            target = match[1].strip('<>')
            if '://' in target or target.startswith('#'):
                continue
            target = target.split('#', 1)[0]
            linked = Path(target) if target.startswith('/') else path.parent / target
            assert linked.exists(), f'Missing local link: {path.name}: {target}'
            links.append({'document': path.name, 'target': target})
    save('local-link-audit.json', {'links_verified': len(links), 'links': links})

    prefixes = {
        'README.md': '2026-11-17：**QA0619公开资料可用性调查完成，完整清除仍未达标，未更新B7**。只查CDNet2014、DAVIS2017、ViSha三家族；无一套公开规格同时覆盖完整主体/软影/可信背景对应与高清实拍参考。仅Range取busStation八对（3.69MiB/42.38s，原生360×240），预定局部81个官方硬影50+至少三帧静态0候选；0不证明全面无影或几何对应。6开发帧已查，2时序留出未解码，backdoor整段仅登记未来来源留出。新求解/模型/训练/清除成片0，停止本轮数据搜索与旧A/B路径扩展；原完整目标/旧门不变。157原片完整SHA、设置/草稿/星级11表与118运行文件保持，仍0.4.62/B7/FTP暂停。[三套资料、实际小样与缺口](qa/v0619-public-data-feasibility/RESULTS.md) · [可行后续](qa/v0619-public-data-feasibility/NEXT-STAGE.md)。\n\n---\n\n',
        'qa/morning-handoff.md': '## QA0619：有界公开资料调查已结束；硬影标签可作局部诊断，完整清除证据仍缺\n\n2026-11-17。[结果](v0619-public-data-feasibility/RESULTS.md) · [元数据/许可](v0619-public-data-feasibility/METADATA-RESEARCH.md) · [下一阶段](v0619-public-data-feasibility/NEXT-STAGE.md)。三家族仅CDNet2014、DAVIS2017、ViSha，无第四套或全库。busStation单序列只取8对，3,873,583B/42.38s；原生360×240，temporalROI300–1250。6开发帧300/360/420/480/540/600，预定64px格网[32,128,96,192]有81个硬影50且至少三帧静态0的同坐标候选，不能作软影干净/完整主体/同面亚像素对应或最终清除真值。720/900保存但未解码，未来来源留出backdoor未取图片；已有A/B、bungalows/peopleInShade、stroller/bmx-trees仍属已知。\n\n本轮新求解、模型推理/训练、RGB清除重放0；不再扩大数据搜索或旧A/B参数/路径，不以标签/测试数量当画质提升。完整53范围/26窗与原0.5px/0.3px/三来源/2码门保持。后续按NEXT-STAGE分别做组件证据或独立标注公开高清实拍，不要求用户重拍/上传，不把基础Beta建议当目标缩减或发布授权。CDNet有作者本机benchmark邀请但标准素材分发许可未明；DAVIS整体NC与新标注许可分开，ViSha许可未知，未取媒体或装产品。\n\n157可读原片完整SHA/路径大小、38历史失联、195资产、设置/星级/草稿11业务表、118运行文件保持。QA0617冻结95项原失败核验，QA0618提案未改。仍B7/0.4.62/PID84224/原实例/FTP暂停、无活跃任务；无UI/升级/包/硬件/NAS/外发/付费/删除。本轮数据调查完成，不是完整清除通过。\n\n---\n\n'}
    documentation = []
    for name, prefix in prefixes.items():
        path = W / name
        old = path.read_bytes()
        assert not old.startswith(prefix.encode()), 'Prefix already applied'
        updated = prefix.encode() + old
        temporary = path.with_name(path.name + '.qa0619.tmp')
        assert not temporary.exists()
        temporary.write_bytes(updated)
        temporary.replace(path)
        assert path.read_bytes().endswith(old)
        documentation.append({'path': name, 'before_bytes': len(old), 'before_SHA256': sha_bytes(old),
                              'after_bytes': len(updated), 'after_SHA256': sha_bytes(updated),
                              'old_body_retained_as_suffix': True})
    save('documentation-preservation.json', documentation)
    save('completion.json', {
        'completed_scope': 'bounded metadata survey of three families, one eight-pair sample and one native label-availability audit; investigation stopped at recorded gaps',
        'candidate_families': protocol['candidate_families'],
        'sample_media_pairs': 8, 'download_bytes': download['transferred_bytes'],
        'download_seconds': download['elapsed_seconds'], 'registered_local_label_witnesses': 81,
        'holdout_pairs_decoded': 0, 'new_solver_or_model_or_training_calls': 0,
        'complete_removal_passed': False, 'complete_shadow_free_reference_or_correspondence_GT_established': False,
        'runtime_updated': False, 'public_release_or_basic_beta_authorized_or_executed': False,
        'full_removal_goal_and_old_gates_retained': True, 'old_failure_entries_verified': len(prior_results),
        'originals_settings_ratings_drafts_and_B7_unchanged': True,
        'next_action': 'component-specific verification or independently reviewed public high-resolution source evidence; do not repeat A/B tuning or enlarge this survey'})
    files = {}
    for path in sorted(Q.rglob('*')):
        if not path.is_file() or '__pycache__' in path.parts or path.name in ('frozen-files.json', 'finish-first.log'):
            continue
        files[str(path.relative_to(W))] = {'bytes': path.stat().st_size, 'sha256': sha(path)}
    for name in prefixes:
        path = W / name
        files[name] = {'bytes': path.stat().st_size, 'sha256': sha(path),
                       'future_additions_must_keep_this_body_as_suffix': True}
    save('frozen-files.json', {'scope': 'QA0619 finite public-data evidence investigation', 'files': files,
                                'runtime_updated': False, 'complete_removal_passed': False})
    print('COMPLETE', len(files), 'frozen files; 81 source-label witnesses; 0 new removal/solver/model; B7 preserved', flush=True)


if __name__ == '__main__':
    main()
