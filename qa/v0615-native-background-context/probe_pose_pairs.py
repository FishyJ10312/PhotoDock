"""Frozen-pose native observations with all old validation identities intact."""
from pathlib import Path
import copy, json, resource, sys, time
Q = Path(__file__).resolve().parent; W = Q.parents[1]
PRIOR = Q.parent / 'v0614-stable-geometry'; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(Q), str(PRIOR), str(OLD), str(W)]
import cv2
import numpy as np
from pose_observations import measurements_at_frozen_pose
from shared_surfaces import fit_fields
from geometry_selection import select_geometry, evidence_digest
from retained_guards import guard_surfaces, role_digest
from stable_support import support_at
from verified_inputs import verify_scene
from context_diagnostics import photometry, point_motion

cv2.setNumThreads(1); clock = time.monotonic(); inputs = verify_scene('b', compiled=True)
protocol = json.loads((Q / 'diagnostic-protocol-before-probe.json').read_text())
root = Q / 'balanced-observations'; dest = Q / 'pose-pair-probes'; dest.mkdir(exist_ok=False)
(dest / 'protocol-before-results.json').write_text(json.dumps({
    'reason': 'global descriptors confused repeated architecture by 72px despite frozen camera; observe only native patches near independently fixed camera pose',
    'verification_references': [0, 23], 'output_main': 0, 'all_sources': list(range(24)),
    'search_radius_px': 2, 'native_LK_window': 15, 'native_LK_maxLevel': 0,
    'cycle_px': .3, 'complete_surface_discovery_and_holdout_px': .5,
    'pretracking_visibility_independent_of_model_residual': True,
    'all_old_designated_points_and_old_groups_retained': True,
    'new_spatial_holdout_assignment': 'exact all-anchor tie-aware support, assigned before selecting original or candidate geometry',
    'new_residual_not_consumed': True, 'new_clean_RGB_truth_not_inferred': True}, indent=2) + '\n')
domain = np.load(PRIOR / 'exact-selection/b/domain.npy')
halo = cv2.dilate(domain.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
yy, xx = np.where(halo); query = np.column_stack((xx + 150, yy + 330)).astype(np.float32)
old_data = {}; old_models = {}; inventory = {}
for i in range(1, 24):
    with np.load(OLD / 'probe/b' / f'{i:02d}-measurements.npz') as a:
        old_data[i] = {k: a[k] for k in a.files}
    old_models[i] = json.loads((OLD / 'probe/b' / f'{i:02d}-fields.json').read_text())['fields'].get('models', [])
    original = json.loads((PRIOR / 'exact-selection/b' / f'{i:02d}-fields.json').read_text())['fields']
    inventory[i] = any(p['accepted'] and p['selection'] == 'original' for p in original.get('models', []))
inventory[0] = False


def load(kind, index):
    with np.load(root / kind / f'{index:02d}.npz') as a:
        return {k: a[k] for k in a.files}


def qualify(m, shape):
    initial = fit_fields(m, shape)
    if initial.get('models'):
        fixed = m['reverse_ref']
        held = np.flatnonzero(((np.floor(fixed[:, 0] / 64) + np.floor(fixed[:, 1] / 64)) % 2) != 0)
        assigned = support_at(initial, fixed[held], accepted_only=False)
        for j, model in enumerate(initial['models']):
            model['holdout_indices'] = held[assigned == j].tolist()
        initial['fresh_spatial_roles_assigned_by_exact_support_before_geometry_selection'] = True
    return initial, select_geometry(m, initial, shape, expected_digest=evidence_digest(m, initial, shape))


summary = []
for reference_index in [0, 23]:
    folder = dest / f'ref-{reference_index:02d}'; folder.mkdir()
    reference = {kind: load(kind, reference_index) for kind in ['crop', 'full']}
    support = {kind: np.full((24, *domain.shape), -1, np.int16) for kind in ['crop', 'full']}
    for i in range(24):
        if i == reference_index:
            continue
        crop_measured = crop_initial = None
        for kind in ['crop', 'full']:
            begun = time.monotonic(); source = load(kind, i)
            m, match = measurements_at_frozen_pose(reference[kind], source)
            initial, fields = qualify(m, reference[kind]['gray'].shape)
            if kind == 'crop':
                crop_measured, crop_initial = m, initial
            guards = []
            def guard(data, models, offset, name):
                return guard_surfaces(fields, data, models, offset, name, expected_roles_digest=role_digest(models))
            if i in old_data:
                guards.append(guard(old_data[i], old_models[i], [150, 330], 'all_frozen_reference0_discovery_and_holdout'))
            if reference_index == 23:
                guards.append(guard(old_data[23], old_models[23], [150, 330], 'all_frozen_reference23_to_main0_discovery_and_holdout'))
            if kind == 'full':
                guards.append(guard(crop_measured, crop_initial.get('models', []), [0, 0], 'all_same_reference_cropped_discovery_and_holdout'))
            for j, model in enumerate(fields.get('models', [])):
                rows = [g[j] for g in guards if g]
                model['all_old_and_crop_guards'] = rows
                model['fresh_original_qualified'] = model['comparison']['original']['accepted']
                model['proposed_delta_not_applied'] = copy.deepcopy(initial['models'][j]['matrix'])
                model['accepted'] = bool(model['fresh_original_qualified'] and all(g['accepted'] for g in rows))
                model['selection'] = 'original' if model['accepted'] else 'none'
                if model['accepted']:
                    model.update(matrix=np.eye(3).tolist(), reverse=np.eye(3).tolist())
            fields['accepted'] = any(p['accepted'] for p in fields.get('models', []))
            support[kind][i, yy, xx] = support_at(fields, query)
            controls = protocol['static_diagnostic_controls_from_visible_content_before_motion_results']
            record = {'reference': reference_index, 'source': i, 'observation': kind,
                      'match': {k: v for k, v in match.items() if k != 'query_status'}, 'fields': fields,
                      'old_original_geometry_colour_inventory_allowed': bool(inventory.get(i, False)),
                      'original_output_main_is_still_0': True, 'new_residual_not_consumed': True,
                      'supported_original_domain_pixels': int(((support[kind][i] >= 0) & domain).sum()),
                      'motion_controls': {name: point_motion(m, box) for name, box in controls.items()},
                      'photometric_controls': {name: photometry(reference[kind]['gray'], source['gray'], reference[kind]['visible'], source['visible'], box) for name, box in controls.items()},
                      'seconds': time.monotonic() - begun}
            np.savez(folder / f'{kind}-{i:02d}-measurements.npz', **m)
            (folder / f'{kind}-{i:02d}-queries.json').write_text(json.dumps(match, indent=2) + '\n')
            (folder / f'{kind}-{i:02d}-fields.json').write_text(json.dumps(record, indent=2) + '\n')
            summary.append({k: v for k, v in record.items() if k not in ['fields', 'motion_controls', 'photometric_controls']})
            print(reference_index, i, kind, match['measured'], 'planes', sum(p['accepted'] for p in fields.get('models', [])), 'domain', record['supported_original_domain_pixels'], flush=True)
    for kind, a in support.items():
        np.save(folder / (kind + '-support.npy'), a)
assert inputs == verify_scene('b', compiled=True)
result = {'records': summary, 'input_contract_before_after_equal': True, 'input_contract_fingerprint': inputs['fingerprint'],
          'all_old_roles_and_global_RGB_geometry_retained': True,
          'seconds': time.monotonic() - clock, 'peak_MiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576}
(dest / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
print('done', result['seconds'], result['peak_MiB'], flush=True)
