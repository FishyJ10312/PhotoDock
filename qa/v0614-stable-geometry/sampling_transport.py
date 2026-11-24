"""Observed RGB and source masks share geometry; sampling unknown is not FG."""
import hashlib
from pathlib import Path
import cv2
import numpy as np
from shared_surfaces import warp_source, _homogeneous
from scoped_transport import store_transport, array_sha

REVISION = 'native-rgb-mask-known-background-transport-v2'


def _project(value, matrix, shape):
    h, w = shape; matrix = _homogeneous(matrix)
    affine = np.array_equal(matrix[2], [0, 0, 1])
    function = cv2.warpAffine if affine else cv2.warpPerspective
    return function(value.astype(np.float32), matrix[:2] if affine else matrix, (w, h),
                    flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)


def transport(rgb, foreground, manual_keep, base, delta, roi, known_background, scope, selection, old_pixels):
    """No mask is invented when a background measurement is unavailable.

    known_background is authorization on the *old* aligned reference grid.
    For a new correction it is conservatively lifted to native pixels, then
    transported with exactly the new RGB geometry. Every positive raw-RGB
    interpolation contributor must be authorized. Original geometry retains
    its original aligned authorization without another mask round trip.
    """
    x, y, r, b = roi; shape = (b - y, r - x)
    if known_background.shape != shape or scope.shape != shape or old_pixels.shape != shape + (3,):
        raise ValueError('matching frozen source ROI evidence required')
    if selection not in ['original', 'candidate']:
        raise ValueError('unqualified geometry has no sampling transport')
    if selection == 'original' and not np.array_equal(_homogeneous(delta), np.eye(3)):
        raise ValueError('original selection must preserve the identity residual')
    if selection == 'candidate':
        prior, _, _, _, _ = warp_source(rgb, foreground, manual_keep, base, np.eye(3), rgb.shape[:2], (x, y))
        if not np.array_equal(prior[y:b, x:r], old_pixels):
            raise ValueError('original RGB transport no longer matches frozen actual source cache')
        del prior
    warped, excluded, keep, native_valid, combined = warp_source(rgb, foreground, manual_keep, base, delta, rgb.shape[:2], (x, y))
    pixels = warped[y:b, x:r].copy()
    if selection == 'original' and not np.array_equal(pixels, old_pixels):
        raise ValueError('qualified original geometry changed actual source RGB')
    if selection == 'original':
        known = np.asarray(known_background, bool).copy()
    else:
        offset = np.array([[1, 0, x], [0, 1, y], [0, 0, 1]], float)
        to_native = np.linalg.inv(_homogeneous(base)) @ offset
        native_known = _project(known_background, to_native, rgb.shape[:2]) > .999999
        known = (_project(native_known, combined, rgb.shape[:2]) > .999999)[y:b, x:r].copy()
    excluded = excluded[y:b, x:r].copy(); keep = keep[y:b, x:r].copy()
    valid = native_valid[y:b, x:r].copy(); support = np.asarray(scope, bool).copy()
    eligible = valid & support & known & ~excluded
    # A manual keep is a required source contribution, not an exclusion mask.
    # If unknown/FG makes it unavailable, the whole colour sampler must reject.
    return {'rgb': pixels, 'excluded': excluded, 'manual-keep': keep,
            'native-valid': valid, 'geometric-support': support,
            'known-background': known, 'eligible': eligible, 'composed': combined,
            'geometry': {'base_matrix': _homogeneous(base).tolist(), 'delta_matrix': _homogeneous(delta).tolist(),
                         'origin': [x, y], 'roi': list(roi), 'selection': selection},
            'foreground_classification_changed': False}


def store_sampling(root, result, binding):
    shape = result['rgb'].shape[:2]
    for name in ['known-background', 'eligible', 'native-valid', 'geometric-support', 'excluded', 'manual-keep']:
        if result[name].shape != shape or result[name].dtype != np.bool_:
            raise ValueError('sampling eligibility requires bound boolean arrays of the same shape')
    expected = result['native-valid'] & result['geometric-support'] & result['known-background'] & ~result['excluded']
    if not np.array_equal(result['eligible'], expected):
        raise ValueError('sampling eligibility is inconsistent with bound surface and known background')
    g = result['geometry']; x, y = g['origin']
    offset = np.array([[1, 0, x], [0, 1, y], [0, 0, 1]], float)
    composed = offset @ _homogeneous(g['delta_matrix']) @ np.linalg.inv(offset) @ _homogeneous(g['base_matrix'])
    if not np.array_equal(composed, result['composed']):
        raise ValueError('actual transport geometry is inconsistent')
    for name in ['base_matrix', 'delta_matrix']:
        if name in binding and not np.array_equal(_homogeneous(binding[name]), _homogeneous(g[name])):
            raise ValueError('claimed geometry does not match actual RGB and mask transport')
    for name in ['origin', 'roi', 'selection']:
        if name in binding and binding[name] != g[name]:
            raise ValueError('claimed geometry scope does not match actual transport')
    binding = dict(binding, **{name: g[name] for name in ['base_matrix', 'delta_matrix', 'origin', 'roi', 'selection']},
                   actual_composed_geometry=composed.tolist())
    extras = {k: result[k] for k in ['known-background', 'eligible']}
    binding = dict(binding, sampling_revision=REVISION,
                   sampling_producer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                   sampling_extra_hashes={name: array_sha(a) for name, a in extras.items()})
    path, info = store_transport(root, result['rgb'], result['excluded'], result['manual-keep'],
                                 result['native-valid'], result['geometric-support'], binding)
    for name, a in extras.items():
        file = path / (name + '.npy')
        if file.exists():
            if array_sha(np.load(file, mmap_mode='r')) != binding['sampling_extra_hashes'][name]:
                raise ValueError('sampling authorization cache payload changed')
        else:
            np.save(file, a)
    return path, info
