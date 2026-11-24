"""Reuse every frozen native match; correct role identities without refitting."""
from pathlib import Path
import copy, json, resource, sys, time
Q = Path(__file__).resolve().parent; W = Q.parents[1]; PRIOR = Q.parent / 'v0614-stable-geometry'; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(Q), str(PRIOR), str(OLD), str(W)]
import cv2
import numpy as np
from verified_inputs import verify_scene
from stable_support import support_at
from retained_guards import guard_surfaces, role_digest
cv2.setNumThreads(1); start = time.monotonic(); before = verify_scene('b', compiled=True)
initial = Q / 'pair-probes'; assert (initial / 'result.json').exists()
dest = Q / 'retained-point-probes'; dest.mkdir(exist_ok=False)
domain = np.load(PRIOR / 'exact-selection/b/domain.npy'); halo = cv2.dilate(domain.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
yy, xx = np.where(halo); query = np.column_stack((xx + 150, yy + 330)).astype(np.float32)
old_data = {}; old_models = {}
for i in range(1, 24):
    with np.load(OLD / 'probe/b' / f'{i:02d}-measurements.npz') as a:
        old_data[i] = {k: a[k] for k in a.files}
    old_models[i] = json.loads((OLD / 'probe/b' / f'{i:02d}-fields.json').read_text())['fields'].get('models', [])
summary = []
for reference in [0, 23]:
    folder = dest / f'ref-{reference:02d}'; folder.mkdir()
    arrays = {kind: np.full((24, *domain.shape), -1, np.int16) for kind in ['crop', 'full']}
    for i in range(24):
        if i == reference:
            continue
        crop_record = json.loads((initial / f'ref-{reference:02d}' / f'crop-{i:02d}-fields.json').read_text())
        with np.load(initial / f'ref-{reference:02d}' / f'crop-{i:02d}-measurements.npz') as a:
            crop_m = {k: a[k] for k in a.files}
        for kind in ['crop', 'full']:
            path = initial / f'ref-{reference:02d}' / f'{kind}-{i:02d}-fields.json'
            record = json.loads(path.read_text()); fields = record['fields']; guards = []
            def check(m, models, offset, name):
                return guard_surfaces(fields, m, models, offset, name, expected_roles_digest=role_digest(models))
            if i in old_data:
                guards.append(check(old_data[i], old_models[i], [150, 330], 'complete_frozen_reference0_model_roles'))
            if reference == 23:
                guards.append(check(old_data[23], old_models[23], [150, 330], 'complete_frozen_reference23_to_main0_roles'))
            if kind == 'full':
                guards.append(check(crop_m, crop_record['fields'].get('models', []), [0, 0], 'complete_same_reference_cropped_model_roles'))
            for j, model in enumerate(fields.get('models', [])):
                rows = [g[j] for g in guards if g]; model['all_old_and_crop_guards'] = rows
                model['accepted'] = bool(model['fresh_original_qualified'] and all(g['accepted'] for g in rows))
                model['selection'] = 'original' if model['accepted'] else 'none'
                if model['accepted']:
                    model['matrix'] = np.eye(3).tolist(); model['reverse'] = np.eye(3).tolist()
            fields['accepted'] = any(p['accepted'] for p in fields.get('models', []))
            arrays[kind][i, yy, xx] = support_at(fields, query)
            record['supported_original_domain_pixels'] = int(((arrays[kind][i] >= 0) & domain).sum())
            record['measurements_path'] = str(initial / f'ref-{reference:02d}' / f'{kind}-{i:02d}-measurements.npz')
            record['correction_to_first_probe'] = 'same frozen designated discovery/holdout identities; unassigned raw matches remain reported uncertain, not new ground-truth constraints'
            (folder / path.name).write_text(json.dumps(record, indent=2) + '\n')
            summary.append({k: v for k, v in record.items() if k not in ['fields', 'motion_controls', 'photometric_controls']})
            print(reference, i, kind, sum(p['accepted'] for p in fields.get('models', [])), record['supported_original_domain_pixels'], flush=True)
    for kind, a in arrays.items():
        np.save(folder / (kind + '-support.npy'), a)
assert before == verify_scene('b', compiled=True)
result = {'records': summary, 'no_new_matching_or_model_refit': True, 'no_original_designated_point_removed': True,
          'unassigned_uncertain_matches_not_relabeled_as_background_or_foreground': True,
          'input_contract_before_after_equal': True, 'input_contract_fingerprint': before['fingerprint'],
          'seconds': time.monotonic() - start, 'peak_MiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576}
(dest / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
print('done', result['seconds'], result['peak_MiB'], flush=True)
