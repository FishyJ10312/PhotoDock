"""All frozen scopes, real RGB joins and controls; no partial adoption."""
from pathlib import Path
import hashlib, json, resource, shutil, sys, time
Q = Path(__file__).resolve().parent; W = Q.parents[1]
PRIOR = Q.parent / 'v0614-stable-geometry'; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(Q), str(PRIOR), str(OLD), str(W)]
import numpy as np
from PIL import Image
from background_graph import shared_background_groups
from conditional_sampler import joint_gate
from imaging import encode
from verified_inputs import verify_scene, sha

start = time.monotonic(); dest = Q / 'complete-scene'; dest.mkdir(exist_ok=False)
contracts = {key: verify_scene(key, compiled=True) for key in 'ab'}
lock = json.loads((PRIOR / 'frozen-files.json').read_text())['files']
def prior_checked(path):
    assert sha(path) == lock[str(path.relative_to(W))]['sha256'], 'prior completed evidence changed'
    return path
inventory = []
for i in range(1, 24):
    r = json.loads(prior_checked(PRIOR / f'exact-selection/b/{i:02d}-fields.json').read_text())
    if any(m['accepted'] and m['selection'] == 'original' for m in r['fields'].get('models', [])):
        inventory.append(i)
domain_b = np.load(prior_checked(PRIOR / 'exact-selection/b/domain.npy'))
graph_rows = []
for version, root in [('global_mutual_SIFT_preserved_roles', Q / 'retained-point-probes'),
                       ('frozen_pose_native', Q / 'pose-pair-probes')]:
    for reference in [0, 23]:
        for kind in ['crop', 'full']:
            with np.load(Q / 'balanced-observations' / kind / f'{reference:02d}.npz') as a:
                points = a['points']
            folder = root / f'ref-{reference:02d}'
            support = np.load(folder / f'{kind}-support.npy', mmap_mode='r')
            records = {i: json.loads((folder / f'{kind}-{i:02d}-fields.json').read_text()) for i in range(24) if i != reference}
            groups = shared_background_groups(reference, points, records, support, domain_b, inventory)
            coverage = np.zeros(domain_b.shape, bool)
            for g in groups:
                region = domain_b.copy()
                for i, j in zip(g['geometry_sources'], g['planes']):
                    region &= support[i] == j
                coverage |= region
            np.save(dest / f'{version}-ref{reference:02d}-{kind}-new-geometry.npy', coverage)
            graph_rows.append({'version': version, 'reference': reference, 'observations': kind,
                               'groups': groups, 'new_connected_geometry_pixels': int(coverage.sum()),
                               'actual_clean_colour_not_inferred_from_registration': True})
assert not any(r['new_connected_geometry_pixels'] for r in graph_rows), 'New nonempty geometry requires separately bound native RGB/FG/keep replay before any adoption'
# Retain qualified original and QA0614 residual paths exactly. Do not throw away
# old geometry merely because a larger observational surface failed.
new_connected = np.zeros(domain_b.shape, bool)
(dest / 'background-graph.json').write_text(json.dumps({'old_original_colour_inventory': inventory, 'variants': graph_rows,
    'old_qualified_geometry_and_RGB_paths_unchanged': True, 'new_connected_geometry_pixels': int(new_connected.sum()),
    'new_source_classification_or_colour_authorization': False}, indent=2) + '\n')

windows = json.loads((W / 'qa/v0610-instance-ownership/whole-instance-candidate-fixed-windows.json').read_text())
scene_rows = []; all_scopes = []; fixed_windows = []
for key in 'ab':
    current = dest / key; current.mkdir()
    meta = json.loads((W / 'qa/v0607-cohort-continuity/cache' / key / 'meta.json').read_text())
    pixels = np.load(W / 'qa/v0607-cohort-continuity/cache' / key / 'pixels.npy', mmap_mode='r')
    eligible = np.load(W / 'qa/v0610-instance-ownership/whole-instance-candidate' / key / 'eligible.npy')
    eligible_sha = hashlib.sha256(eligible.tobytes()).hexdigest()
    count = eligible.sum(0, dtype=np.int16); baseline = np.zeros(pixels.shape[1:], np.float32)
    for i in range(24):
        baseline += np.where(eligible[i, ..., None], pixels[i], 0)
    baseline /= np.maximum(count, 1)[..., None]
    x, y, r, b = meta['box']
    original = W / 'qa/v0610-instance-ownership/composed-whole' / key / 'output.png'
    actual_before = np.array(Image.open(original))
    assert np.array_equal(encode(baseline), actual_before[y:b, x:r]), 'real float samples must reproduce actual export'
    shutil.copyfile(original, current / 'before.png')
    shutil.copyfile(original, current / 'after-whole-candidate-rejected.png')
    actual_after = np.array(Image.open(current / 'after-whole-candidate-rejected.png'))
    assert np.array_equal(actual_before, actual_after)
    support = np.load(prior_checked(PRIOR / 'exact-selection' / key / 'three-view-correspondence.npy'))
    scopes = json.loads(prior_checked(PRIOR / 'exact-selection' / key / 'whole-scopes.json').read_text())
    whole_joint = joint_gate(pixels, eligible, np.ones(baseline.shape[:2], bool), baseline)
    for index, row in enumerate(scopes):
        mask = np.load(prior_checked(PRIOR / 'exact-selection' / key / f'scope-{index:02d}.npy'))
        yy, xx = np.where(mask)
        ya, xa = max(0, int(yy.min()) - 1), max(0, int(xx.min()) - 1)
        yb, xb = min(mask.shape[0], int(yy.max()) + 2), min(mask.shape[1], int(xx.max()) + 2)
        local = (slice(ya, yb), slice(xa, xb)); small = mask[local]
        joint = joint_gate(pixels[(slice(None),) + local], eligible[(slice(None),) + local], small, baseline[local])
        # Exact crop plus one real neighbour preserves every original requested
        # internal AND external edge. It never reduces the requested mask.
        expected_edges = int((mask[:-1] | mask[1:]).sum() + (mask[:, :-1] | mask[:, 1:]).sum())
        assert joint['joint_edges_measured'] == expected_edges
        original_geometry = int((support & mask).sum())
        all_scopes.append({'scene': key, 'index': index, 'source': row['source'], 'world_box': row['world_box'],
                           'original_scope_pixels': int(mask.sum()), 'old_retained_geometry_pixels': original_geometry,
                           'new_connected_geometry_pixels': 0, 'entire_geometry': original_geometry == int(mask.sum()),
                           'actual_retained_export_join': joint, 'no_new_complete_removal_adopted': True})
    for row in windows:
        if row['scene'] != key:
            continue
        wx, wy, wr, wb = row['box']
        assert np.array_equal(actual_before[wy:wb, wx:wr], actual_after[wy:wb, wx:wr])
        fixed_windows.append({'scene': key, 'window': row['window'], 'box': row['box'], 'RGB_bit_exact': True,
                              'source_selection_unchanged': True, 'relative_to_QA0610_research_not_runtime_B7': True})
    assert hashlib.sha256(eligible.tobytes()).hexdigest() == eligible_sha
    scene_rows.append({'scene': key, 'actual_original_float_mean_reproduced': True, 'original_scopes_checked': len(scopes),
                       'whole_ROI_actual_join': whole_joint, 'final_RGB_changed_pixels': 0,
                       'baseline_actual_eligibility_unchanged': True, 'new_body_or_shadow_quality_passed': False})
    print(key, 'all scopes', len(scopes), 'whole join', whole_joint['maximum_join_codes'], 'adopted', False, flush=True)

assert len(all_scopes) == 53 and len(fixed_windows) == 26
assert all(contracts[key] == verify_scene(key, compiled=True) for key in 'ab')
for key, value in contracts.items():
    (dest / ('input-contract-' + key + '.json')).write_text(json.dumps(value, indent=2) + '\n')
report = {'all_original_53_scopes_checked': True, 'all_scope_rows': all_scopes,
          'whole_geometry_scopes_passed': sum(r['entire_geometry'] for r in all_scopes),
          'scenes': scene_rows, 'fixed_windows': fixed_windows, 'new_connected_geometry_pixels': 0,
          'original_background_and_shadow_proposals_not_independent_truth': True,
          'complete_body_shadow_and_join_quality_passed': False,
          'no_blur_feather_generated_RGB_or_colour_correction': True,
          'no_new_source_foreground_or_manual_keep_changes': True,
          'input_contract_before_after_equal': True,
          'seconds': time.monotonic() - start, 'peak_MiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576}
(dest / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({k: v for k, v in report.items() if k not in ['all_scope_rows', 'fixed_windows', 'scenes']}, indent=2), flush=True)
