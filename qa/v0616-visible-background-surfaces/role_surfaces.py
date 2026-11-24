"""Predeclared content roles; every measurable point challenges its whole role."""
import copy, hashlib, json
import cv2
import numpy as np
from shared_surfaces import _two_dimensional
from geometry_selection import select_geometry, evidence_digest
from retained_guards import role_digest


def rasterize_roles(definition, shape):
    labels = np.zeros(shape, np.int16)
    for role in definition['roles']:
        for polygon in role['polygons']:
            cv2.fillPoly(labels, [np.asarray(polygon, np.int32)], int(role['id']))
    return labels


def point_roles(labels, points, margin=12):
    xy = np.rint(points).astype(int)
    inside = (xy[:, 0] >= 0) & (xy[:, 1] >= 0) & (xy[:, 0] < labels.shape[1]) & (xy[:, 1] < labels.shape[0])
    result = np.zeros(len(points), np.int16)
    if margin <= 0:
        idx = np.flatnonzero(inside)
        result[idx] = labels[xy[idx, 1], xy[idx, 0]]
        return result
    for role in np.unique(labels):
        if not role:
            continue
        distance = cv2.distanceTransform(np.pad((labels == role).astype(np.uint8), 1), cv2.DIST_L2, 5)[1:-1, 1:-1]
        idx = np.flatnonzero(inside)
        if len(idx):
            good = distance[xy[idx, 1], xy[idx, 0]] > margin
            result[idx[good]] = role
    return result


def qualify_role_surfaces(measured, predeclared_query_roles, definition, shape, *, query_status):
    """No RANSAC removes hard queries. No fitted residual is applied."""
    n = len(measured['src']); fixed = np.asarray(measured['reverse_ref'], np.float32)
    ids = np.asarray(measured['reference_indices'], int)
    status = np.asarray(query_status)
    if len(status) != len(predeclared_query_roles) or not np.array_equal(np.flatnonzero(status == 'measured'), ids):
        raise ValueError('complete predeclared query identities/statuses must match measured observations')
    roles = np.asarray(predeclared_query_roles)[ids]
    train = np.flatnonzero(((np.floor(fixed[:, 0] / 64) + np.floor(fixed[:, 1] / 64)) % 2) == 0)
    held = np.setdiff1d(np.arange(n), train)
    fields = {'accepted': False, 'models': [], 'training_points': fixed[train].tolist(),
              'training_labels': np.full(len(train), -1, int).tolist(), 'hulls': [],
              'all_measured_queries_retained_no_RANSAC_tail_deleted': True,
              'predeclared_query_roles_sha256': hashlib.sha256(np.asarray(predeclared_query_roles).tobytes()).hexdigest(),
              'unlabeled_or_flowing_queries_reported_unknown_not_foreground': np.flatnonzero((roles == 0) | (roles == 4)).tolist()}
    training_labels = np.full(len(train), -1, int)
    for role in definition['roles']:
        if not role['geometry_hypothesis']:
            continue
        discovery = train[roles[train] == role['id']]; holdout = held[roles[held] == role['id']]
        independently_observable = ~np.isin(status, ['reference_patch_unobservable', 'source_patch_unobservable'])
        missing = np.flatnonzero((np.asarray(predeclared_query_roles) == role['id']) & independently_observable & (status != 'measured'))
        if len(discovery) < 3:
            continue
        j = len(fields['models']); training_labels[np.isin(train, discovery)] = j
        fields['hulls'].append(cv2.convexHull(fixed[discovery])[:, 0].tolist())
        fields['models'].append({'matrix': np.eye(3).tolist(), 'reverse': np.eye(3).tolist(),
                                 'discovery_indices': discovery.tolist(), 'holdout_indices': holdout.tolist(),
                                 'discovery_reference_ids': ids[discovery].tolist(), 'accepted': False,
                                 'observation_role_id': role['id'], 'observation_role_name': role['name'],
                                 'unmeasured_independently_observable_query_ids': missing.tolist(),
                                 'all_measured_role_points_not_filtered_by_geometry_error': True})
    fields['training_labels'] = training_labels.tolist()
    result = select_geometry(measured, fields, shape, expected_digest=evidence_digest(measured, fields, shape))
    for model in result.get('models', []):
        if model['unmeasured_independently_observable_query_ids']:
            model['accepted'] = False; model['selection'] = 'none'
            model['reason'] = 'entire_role_has_unresolved_visible_native_queries'
    result['accepted'] = any(m['accepted'] for m in result['models'])
    return result


def guard_frozen_roles(fields, measured, frozen_models, offset, labels, *, expected_roles_digest):
    if role_digest(frozen_models) != expected_roles_digest:
        raise ValueError('old discovery/holdout identity changed')
    n = len(measured['src'])
    designated = np.array(sorted({int(i) for m in frozen_models for k in ['discovery_indices', 'holdout_indices'] for i in m[k]}), int)
    if len(designated) and (designated.min() < 0 or designated.max() >= n):
        raise ValueError('old designated observation absent')
    # Exact predeclared material labels, including boundary centres, challenge
    # their role. Old points are never dropped for a bad residual or a new mask.
    coords = np.concatenate([measured[k] for k in ['src', 'ref', 'reverse_src', 'reverse_ref']]) + np.asarray(offset)
    roles = point_roles(labels, coords, margin=-1).reshape(4, -1)
    error = np.maximum(np.linalg.norm(measured['src'] - measured['ref'], axis=1),
                       np.linalg.norm(measured['reverse_src'] - measured['reverse_ref'], axis=1))
    rows = []
    for model in fields.get('models', []):
        role = model['observation_role_id']
        associated = designated[(roles[:, designated] == role).any(0)]
        bad = associated[(error[associated] > .5) | (measured['cycles'][associated] > .3)]
        rows.append({'observation_role_id': role, 'frozen_roles_digest': expected_roles_digest,
                     'all_old_designated_indices_retained': designated.tolist(),
                     'all_old_indices_challenging_predeclared_role': associated.tolist(),
                     'bad_old_indices': bad.tolist(), 'accepted': not len(bad),
                     'maximum_old_error': float(error[associated].max()) if len(associated) else None})
    return rows
