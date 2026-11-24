"""Two fixed verification references, all original frames; no source warp changes."""
from pathlib import Path
import copy, hashlib, json, resource, sys, time
Q = Path(__file__).resolve().parent; W = Q.parents[1]; PRIOR = Q.parent / 'v0614-stable-geometry'; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(Q), str(PRIOR), str(OLD), str(W)]
import cv2
import numpy as np
from shared_surfaces import measurements, fit_fields
from geometry_selection import select_geometry, evidence_digest
from stable_support import support_at
from verified_inputs import verify_scene
from context_diagnostics import photometry, point_motion
cv2.setNumThreads(1); clock = time.monotonic(); inputs = verify_scene('b', compiled=True)
protocol = json.loads((Q / 'diagnostic-protocol-before-probe.json').read_text())
root = Q / 'balanced-observations'; dest = Q / 'pair-probes'; dest.mkdir(exist_ok=False)
domain = np.load(PRIOR / 'exact-selection/b/domain.npy'); halo = cv2.dilate(domain.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
yy, xx = np.where(halo); query = np.column_stack((xx + 150, yy + 330)).astype(np.float32)
old_data = {}; inventory = {}
for i in range(1, 24):
    raw = np.load(OLD / 'probe/b' / f'{i:02d}-measurements.npz'); old_data[i] = {k: raw[k] for k in raw.files}
    fields = json.loads((PRIOR / 'exact-selection/b' / f'{i:02d}-fields.json').read_text())['fields']
    inventory[i] = any(p['accepted'] and p['selection'] == 'original' for p in fields.get('models', []))
inventory[0] = False
def load(kind, index):
    with np.load(root / kind / f'{index:02d}.npz') as source:
        obs = {k: source[k] for k in source.files}
    obs.setdefault('descriptors', None)
    return obs
def original_guard(fields, measured, global_offset, label):
    if not fields.get('models') or not len(measured['src']):
        return []
    coordinates = np.concatenate([measured[k] for k in ['src', 'ref', 'reverse_src', 'reverse_ref']]) + np.asarray(global_offset, np.float32)
    assigned = support_at(fields, coordinates, accepted_only=False).reshape(4, -1)
    error = np.maximum(np.linalg.norm(measured['src'] - measured['ref'], axis=1),
                       np.linalg.norm(measured['reverse_src'] - measured['reverse_ref'], axis=1))
    rows = []
    for j in range(len(fields['models'])):
        ids = np.flatnonzero((assigned == j).any(0))
        bad = ids[(error[ids] > .5) | (measured['cycles'][ids] > .3)]
        rows.append({'name': label, 'all_original_points_preserved_in_record': len(error),
                     'original_indices_associated_with_this_new_surface': ids.tolist(),
                     'bad_original_indices': bad.tolist(), 'accepted': len(bad) == 0,
                     'maximum_associated_original_error': float(error[ids].max()) if len(ids) else None})
    return rows
summary = []
for reference_index in [0, 23]:
    folder = dest / f'ref-{reference_index:02d}'; folder.mkdir()
    reference = {kind: load(kind, reference_index) for kind in ['crop', 'full']}
    support = {kind: np.full((24, *domain.shape), -1, np.int16) for kind in ['crop', 'full']}
    for i in range(24):
        if i == reference_index:
            continue
        crop_measured = None
        for kind in ['crop', 'full']:
            begun = time.monotonic(); source = load(kind, i)
            m, match = measurements(reference[kind], source)
            if kind == 'crop':
                crop_measured = m
            initial = fit_fields(m, reference[kind]['gray'].shape)
            fields = select_geometry(m, initial, reference[kind]['gray'].shape,
                                     expected_digest=evidence_digest(m, initial, reference[kind]['gray'].shape))
            # No newly fitted residual is consumed. The old fixed base geometry
            # must satisfy every fresh and original challenge in this surface.
            guards = []
            if i in old_data:
                guards.append(original_guard(fields, old_data[i], [150, 330], 'frozen_reference0_source_points'))
            if reference_index == 23:
                guards.append(original_guard(fields, old_data[23], [150, 330], 'frozen_reference23_camera_to_main0_points'))
            if kind == 'full':
                guards.append(original_guard(fields, crop_measured, [0, 0], 'same_reference_complete_crop_measurements'))
            for j, model in enumerate(fields.get('models', [])):
                rows = [group[j] for group in guards if group]
                model['all_old_and_crop_guards'] = rows
                model['fresh_original_qualified'] = model['comparison']['original']['accepted']
                model['proposed_delta_not_applied'] = copy.deepcopy(initial['models'][j]['matrix'])
                model['accepted'] = bool(model['fresh_original_qualified'] and all(g['accepted'] for g in rows))
                model['selection'] = 'original' if model['accepted'] else 'none'
                if model['accepted']:
                    model['matrix'] = np.eye(3).tolist(); model['reverse'] = np.eye(3).tolist()
            fields['accepted'] = any(p['accepted'] for p in fields.get('models', []))
            support[kind][i, yy, xx] = support_at(fields, query)
            motion = {name: point_motion(m, box) for name, box in protocol['static_diagnostic_controls_from_visible_content_before_motion_results'].items()}
            photo = {name: photometry(reference[kind]['gray'], source['gray'], reference[kind]['visible'], source['visible'], box)
                     for name, box in protocol['static_diagnostic_controls_from_visible_content_before_motion_results'].items()}
            record = {'reference': reference_index, 'source': i, 'observation': kind, 'match': match, 'fields': fields,
                      'old_original_geometry_colour_inventory_allowed': bool(inventory.get(i, False)),
                      'candidate_geometry_refit_not_applied': True,
                      'original_output_main_is_still_0': True,
                      'supported_original_domain_pixels': int(((support[kind][i] >= 0) & domain).sum()),
                      'motion_controls': motion, 'photometric_controls': photo, 'seconds': time.monotonic() - begun}
            np.savez(folder / f'{kind}-{i:02d}-measurements.npz', **m)
            (folder / f'{kind}-{i:02d}-fields.json').write_text(json.dumps(record, indent=2) + '\n')
            summary.append({k: v for k, v in record.items() if k not in ['fields', 'motion_controls', 'photometric_controls']})
            print(reference_index, i, kind, 'matches', match['measured'], 'planes', sum(p['accepted'] for p in fields.get('models', [])),
                  'support', record['supported_original_domain_pixels'], flush=True)
    for kind in support:
        np.save(folder / (kind + '-support.npy'), support[kind])
assert verify_scene('b', compiled=True) == inputs
result = {'records': summary, 'input_contract_before_after_equal': True, 'input_contract_fingerprint': inputs['fingerprint'],
          'old_matrices_and_all_old_point_sets_retained': True, 'source_foreground_and_output_scope_unchanged': True,
          'new_geometry_residuals_not_applied': True, 'seconds': time.monotonic() - clock,
          'peak_MiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576}
(dest / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
print('done', result['seconds'], result['peak_MiB'], flush=True)
