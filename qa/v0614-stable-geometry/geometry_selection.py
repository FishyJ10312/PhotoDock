"""Choose qualified original geometry before any new residual correction.

This module changes geometry authorization only. It never edits foreground
classification or certifies unshadowed colour. Candidate and original share
every original discovery point, spatial holdout and potential support region.
"""
import copy
import hashlib
import json
import cv2
import numpy as np
from shared_surfaces import apply, _homogeneous, _two_dimensional
from stable_support import REVISION as SUPPORT_REVISION

REVISION = 'qualified-original-first-frozen-evidence-v2'


def evidence_digest(measured, fields, shape):
    """Bind the *frozen* full point assignments, not a newly queried subset."""
    digest = hashlib.sha256(json.dumps({'fields': fields, 'shape': list(shape)}, sort_keys=True).encode())
    for name in sorted(measured):
        a = np.ascontiguousarray(measured[name])
        digest.update(json.dumps([name, a.shape, a.dtype.str]).encode()); digest.update(a.tobytes())
    return digest.hexdigest()


def _bounds(matrix, shape):
    m = _homogeneous(matrix)
    if not np.array_equal(m[2], [0, 0, 1]):
        return False
    scale = np.linalg.svd(m[:2, :2], compute_uv=False)
    angle = abs(np.degrees(np.arctan2(m[1, 0] - m[0, 1], m[0, 0] + m[1, 1])))
    h, w = shape
    corners = np.array([[0, 0], [w - 1, 0], [0, h - 1], [w - 1, h - 1]], float)
    return bool(scale.min() >= .98 and scale.max() <= 1.02 and scale.max() / scale.min() <= 1.035
                and angle <= 1.5 and np.linalg.norm(apply(m, corners) - corners, axis=1).max() <= 32)


def _qualify(m, discovery, held, forward, reverse, shape):
    indices = np.concatenate((discovery, held))
    if (len(discovery) < 12 or len(held) < 6 or
            not all(_two_dimensional(np.asarray(m[key])[ids])
                    for key in ['ref', 'reverse_ref'] for ids in [discovery, held])):
        return {'accepted': False, 'reason': 'two_dimensional_discovery_or_complete_holdout_missing',
                'discovery_points': len(discovery), 'holdout_points': len(held)}
    try:
        f = _homogeneous(forward); r = _homogeneous(reverse)
    except (ValueError, np.linalg.LinAlgError):
        return {'accepted': False, 'reason': 'invalid_residual_geometry'}
    src = np.asarray(m['src'])[indices]; ref = np.asarray(m['ref'])[indices]
    reverse_src = np.asarray(m['reverse_src'])[indices]; reverse_ref = np.asarray(m['reverse_ref'])[indices]
    error = np.maximum(np.linalg.norm(apply(f, src) - ref, axis=1),
                       np.linalg.norm(apply(r, reverse_ref) - reverse_src, axis=1))
    cycle = np.maximum(np.linalg.norm(apply(r, apply(f, src)) - src, axis=1),
                       np.linalg.norm(apply(f, apply(r, reverse_ref)) - reverse_ref, axis=1))
    observed = np.asarray(m['cycles'])[indices]
    if not np.isfinite(error).all() or not np.isfinite(cycle).all() or not np.isfinite(observed).all():
        return {'accepted': False, 'reason': 'nonfinite_correspondence_observation'}
    split = len(discovery)
    result = {'accepted': False, 'discovery_points': split, 'holdout_points': len(held),
              'maximum_discovery_px': float(error[:split].max()),
              'maximum_holdout_px': float(error[split:].max()),
              'holdout_RMSE': float(np.sqrt(np.mean(error[split:] ** 2))),
              'maximum_model_roundtrip_px': float(cycle.max()),
              'maximum_observed_cycle_px': float(observed.max()),
              'same_complete_unfiltered_point_set': True}
    if not _bounds(f, shape) or not _bounds(r, shape):
        reason = 'original_geometry_bounds_exceeded'
    elif result['maximum_observed_cycle_px'] > .3:
        reason = 'observed_cycle_exceeds_point_three'
    elif result['maximum_model_roundtrip_px'] > .3:
        reason = 'independent_model_cycle_exceeds_point_three'
    elif result['maximum_discovery_px'] > .5:
        reason = 'complete_discovery_exceeds_half_pixel'
    elif result['maximum_holdout_px'] > .5:
        reason = 'complete_spatial_holdout_exceeds_half_pixel'
    else:
        reason = 'all_original_geometry_evidence_qualified'; result['accepted'] = True
    result['reason'] = reason
    return result


def select_geometry(measured, fields, shape, *, expected_digest):
    """Preserve a good base transform; otherwise admit only a qualified delta.

    The base coordinates are already in the frozen global reference grid, so
    identity is the original residual geometry. No model fitting happens here.
    Keep the entire serialized assignment from the frozen evidence. Re-querying
    the legacy tie-ambiguous nearest tree can change the set. The controller
    must get expected_digest from independently verified immutable inputs.
    """
    if evidence_digest(measured, fields, shape) != expected_digest:
        raise ValueError('complete spatial holdout or frozen source evidence changed')
    output = copy.deepcopy(fields)
    output.update(selector_revision=REVISION, foreground_classification_changed=False,
                  colour_or_complete_removal_certified=False)
    if not fields.get('models'):
        output.update(accepted=False, reason='no_original_surface_hypotheses')
        return output
    fixed = np.asarray(measured['reverse_ref'], np.float32)
    train = np.flatnonzero(((np.floor(fixed[:, 0] / 64) + np.floor(fixed[:, 1] / 64)) % 2) == 0)
    held = np.flatnonzero(~np.isin(np.arange(len(fixed)), train))
    training = np.asarray(fields['training_points'], np.float32)
    labels = np.asarray(fields['training_labels'], np.int32)
    if not np.array_equal(training, fixed[train]) or len(labels) != len(train):
        raise ValueError('frozen reference-only discovery assignment changed')
    hulls = [np.asarray(h, np.float32).reshape(-1, 1, 2) for h in fields['hulls']]
    scope = {'training_points': fields['training_points'], 'training_labels': fields['training_labels'],
             'hulls': fields['hulls'], 'shape': list(shape), 'support_algorithm': SUPPORT_REVISION}
    output['same_potential_support_sha256'] = hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()
    for j, (before, result) in enumerate(zip(fields['models'], output['models'])):
        discovery = np.asarray(before['discovery_indices'], int)
        whole_held = np.asarray(before['holdout_indices'], int)
        if not np.array_equal(np.unique(whole_held), whole_held) or not np.isin(whole_held, held).all():
            raise ValueError('complete spatial holdout has duplicate or non-holdout members')
        if not np.array_equal(train[labels == j], discovery):
            raise ValueError('complete discovery plane membership changed')
        if not np.array_equal(cv2.convexHull(fixed[discovery]), hulls[j]):
            raise ValueError('frozen surface support hull changed')
        expected_ids = np.asarray(measured['reference_indices'])[discovery].tolist()
        if before['discovery_reference_ids'] != expected_ids:
            raise ValueError('reference anchor identities changed')
        original = _qualify(measured, discovery, whole_held, np.eye(3), np.eye(3), shape)
        candidate = _qualify(measured, discovery, whole_held, before['matrix'], before['reverse'], shape)
        selected = 'original' if original['accepted'] else 'candidate' if candidate['accepted'] else 'none'
        chosen = original if selected == 'original' else candidate
        result.update(selection=selected, accepted=selected != 'none',
                      comparison={'original': original, 'candidate': candidate},
                      reason='qualified_original_preferred' if selected == 'original' else
                             'only_qualified_new_residual' if selected == 'candidate' else 'neither_geometry_qualified',
                      same_complete_spatial_holdout=True, same_potential_support=True)
        if selected == 'original':
            result.update(matrix=np.eye(3).tolist(), reverse=np.eye(3).tolist())
        if selected != 'none':
            result.update(maximum_holdout_px=chosen['maximum_holdout_px'],
                          maximum_roundtrip_px=max(chosen['maximum_model_roundtrip_px'], chosen['maximum_observed_cycle_px']))
    output['accepted'] = any(p['accepted'] for p in output['models'])
    output['reason'] = 'same_evidence_original_first_selection'
    return output
