"""Preserve frozen validation identities; uncertain raw matches are not truth."""
import hashlib, json
import numpy as np
from stable_support import support_at


def role_digest(models):
    roles = [{'discovery': m['discovery_indices'], 'heldout': m['holdout_indices']} for m in models]
    return hashlib.sha256(json.dumps(roles, sort_keys=True).encode()).hexdigest()


def guard_surfaces(fields, measured, frozen_models, offset, label, *, expected_roles_digest):
    if role_digest(frozen_models) != expected_roles_digest:
        raise ValueError('frozen validation role assignment changed')
    if not fields.get('models'):
        return []
    n = len(measured['src'])
    assigned_ids = np.array(sorted({int(i) for m in frozen_models for key in ['discovery_indices', 'holdout_indices'] for i in m[key]}), int)
    if len(assigned_ids) and (assigned_ids.min() < 0 or assigned_ids.max() >= n):
        raise ValueError('frozen validation point outside original measurements')
    coordinates = np.concatenate([measured[k] for k in ['src', 'ref', 'reverse_src', 'reverse_ref']]) + np.asarray(offset, np.float32)
    assignment = support_at(fields, coordinates, accepted_only=False).reshape(4, -1) if n else np.empty((4, 0), int)
    error = np.maximum(np.linalg.norm(measured['src'] - measured['ref'], axis=1),
                       np.linalg.norm(measured['reverse_src'] - measured['reverse_ref'], axis=1))
    unassigned = np.setdiff1d(np.arange(n), assigned_ids)
    rows = []
    for j in range(len(fields['models'])):
        in_surface = (assignment == j).any(0)
        ids = assigned_ids[in_surface[assigned_ids]]
        unknown = unassigned[in_surface[unassigned]]
        bad = ids[(error[ids] > .5) | (measured['cycles'][ids] > .3)]
        rows.append({'name': label, 'frozen_roles_digest': expected_roles_digest,
                     'entire_original_discovery_and_holdout_indices_retained': assigned_ids.tolist(),
                     'original_indices_associated_with_this_new_surface': ids.tolist(),
                     'bad_original_indices': bad.tolist(), 'accepted': len(bad) == 0,
                     'maximum_associated_original_error': float(error[ids].max()) if len(ids) else None,
                     'unassigned_raw_matches_not_validation_truth': unknown.tolist(),
                     'maximum_unassigned_raw_error_reported_not_used_to_delete_any_validation_point': float(error[unknown].max()) if len(unknown) else None})
    return rows
