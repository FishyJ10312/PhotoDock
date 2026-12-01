"""Native patch translation with photometric nuisance, never corrected output RGB."""
from collections import Counter
import cv2
import numpy as np

REVISION = 'native-patch-translation-appearance-nuisance-v3'


def _distance(visible):
    return cv2.distanceTransform(np.pad(visible.astype(np.uint8), 1), cv2.DIST_L2, 5)[1:-1, 1:-1]


def _inside(coords, distance):
    safe = np.where(np.isfinite(coords), coords, -100)
    x, y = np.rint(safe).astype(int).T
    bounded = np.isfinite(coords).all(1) & (x >= 0) & (y >= 0) & (x < distance.shape[1]) & (y < distance.shape[0])
    return bounded & (distance[np.clip(y, 0, distance.shape[0] - 1), np.clip(x, 0, distance.shape[1] - 1)] > 12)


def _patch(image, centers, offsets):
    coords = centers[:, None, :] + offsets[None, :, :]
    x, y = coords[..., 0], coords[..., 1]
    x0 = np.clip(np.floor(x).astype(int), 0, image.shape[1] - 2)
    y0 = np.clip(np.floor(y).astype(int), 0, image.shape[0] - 2)
    fx, fy = x - x0, y - y0
    a, b, c, d = image[y0, x0], image[y0, x0 + 1], image[y0 + 1, x0], image[y0 + 1, x0 + 1]
    value = (1 - fy) * ((1 - fx) * a + fx * b) + fy * ((1 - fx) * c + fx * d)
    gx = (1 - fy) * (b - a) + fy * (d - c)
    gy = (1 - fx) * (c - a) + fx * (d - b)
    return value, gx, gy


def track_native(source_image, target_image, source_points, target_initial, *, max_iterations=40):
    """Four-parameter Gauss Newton, positive appearance slope, 15px patches.

    Rank is measured from native intensities, before any plane fitting. All
    queries retain an explicit status. No residual-error tail is deleted, and
    the camera pose is an initialization, never a forced zero displacement.
    """
    if len(source_points) != len(target_initial):
        raise ValueError('paired query identities required')
    ys, xs = np.mgrid[-7:8, -7:8]; offsets = np.column_stack((xs.ravel(), ys.ravel())).astype(float)
    source = np.asarray(source_image, np.float64) / 255
    target = np.asarray(target_image, np.float64) / 255
    # Integer native samples are bilinear knots. One-sided derivatives can
    # trap a real negative translation on the wrong side of the knot. Centered
    # native gradients measure both sides; neither RGB nor output is smoothed.
    grad_y, grad_x = np.gradient(target)
    result = np.asarray(target_initial, np.float64).copy()
    valid = np.zeros(len(result), bool); slopes = np.full(len(result), np.nan); offsets_out = slopes.copy()
    for start in range(0, len(result), 256):
        stop = min(start + 256, len(result)); sp = np.asarray(source_points[start:stop], np.float64)
        tp = result[start:stop].copy()
        r, _, _ = _patch(source, sp, offsets)
        mean, std = r.mean(1), r.std(1)
        r = (r - mean[:, None]) / np.maximum(std, 1e-12)[:, None]
        t, _, _ = _patch(target, tp, offsets)
        a = np.mean(r * (t - t.mean(1)[:, None]), axis=1); b = t.mean(1)
        active = std > 1e-6; ok = active.copy()
        for _ in range(max_iterations):
            if not active.any():
                break
            t, _, _ = _patch(target, tp, offsets)
            gx, _, _ = _patch(grad_x, tp, offsets)
            gy, _, _ = _patch(grad_y, tp, offsets)
            residual = t - a[:, None] * r - b[:, None]
            jacobian = np.stack((gx, gy, -r, -np.ones_like(r)), axis=-1)
            normal = np.einsum('npi,npj->nij', jacobian, jacobian)
            eigen = np.linalg.eigvalsh(normal)
            full_rank = eigen[:, 0] > np.maximum(1e-10, eigen[:, -1] * 1e-8)
            ok &= full_rank
            active &= full_rank
            safe_normal = normal.copy(); safe_normal[~active] = np.eye(4)
            rhs = np.einsum('npi,np->ni', jacobian, residual); rhs[~active] = 0
            step = -np.linalg.solve(safe_normal, rhs[..., None])[..., 0]
            # Bounded optimization step is not a bound on the final observation.
            # A genuinely displaced patch remains displaced and can fail .5px.
            scale = np.maximum(1., np.linalg.norm(step[:, :2], axis=1))
            step /= scale[:, None]
            tp += step[:, :2]; a += step[:, 2]; b += step[:, 3]
            converged = (np.linalg.norm(step[:, :2], axis=1) <= .0002) & (np.max(np.abs(step[:, 2:]), axis=1) <= 1e-5)
            active &= ~converged
        # Reaching an iteration limit is unknown evidence, not convergence.
        ok &= ~active
        ok &= np.isfinite(tp).all(1) & np.isfinite(a) & np.isfinite(b) & (a > 0)
        result[start:stop] = tp
        valid[start:stop] = ok
        slopes[start:stop] = a / np.maximum(std, 1e-12)
        offsets_out[start:stop] = (b - a * mean / np.maximum(std, 1e-12)) * 255
    return result.astype(np.float32), valid, {'appearance_gain': slopes, 'appearance_offset_codes': offsets_out}


def measurements_at_frozen_pose(reference, source):
    if reference['gray'].shape != source['gray'].shape:
        raise ValueError('separately frozen global camera canvas required')
    for obs in [reference, source]:
        if obs['gray'].dtype != np.uint8 or obs['gray'].ndim != 2 or obs['visible'].shape != obs['gray'].shape:
            raise ValueError('native gray and independent visibility required')
    points = np.asarray(reference['points'], np.float32)
    if points.ndim != 2 or points.shape[1] != 2 or not np.isfinite(points).all():
        raise ValueError('finite native query positions required')
    status = np.full(len(points), 'pending', object)
    refdist, srcdist = _distance(reference['visible']), _distance(source['visible'])
    refok, srcok = _inside(points, refdist), _inside(points, srcdist)
    status[~refok] = 'reference_patch_unobservable'; status[refok & ~srcok] = 'source_patch_unobservable'
    ids = np.flatnonzero(refok & srcok)
    empty = {k: np.empty((0, 2), np.float32) for k in ['src', 'ref', 'reverse_src', 'reverse_ref']}
    empty.update(reference_indices=np.empty(0, np.int32), cycles=np.empty(0, np.float32))
    def report():
        return {'revision': REVISION, 'reference_queries': len(points), 'measured': int((status == 'measured').sum()),
                'query_status': status.tolist(), 'query_status_counts': dict(Counter(status.tolist())),
                'no_filter_by_fitted_model_error': True, 'no_adjusted_RGB_returned_to_composition': True,
                'old_validation_identities_unchanged': True}
    if not len(ids):
        return empty, report()
    ra = points[ids]; sb = ra.copy()
    f, fs, _ = track_native(source['gray'], reference['gray'], sb, ra.copy())
    back, bs, _ = track_native(reference['gray'], source['gray'], f, sb.copy())
    r, rs, _ = track_native(reference['gray'], source['gray'], ra, sb.copy())
    again, ss, _ = track_native(source['gray'], reference['gray'], r, ra.copy())
    cycles = np.maximum(np.linalg.norm(back - sb, axis=1), np.linalg.norm(again - ra, axis=1))
    good = fs & bs & rs & ss & np.isfinite(cycles)
    status[ids] = 'native_structure_or_tracking_unobservable'
    status[ids[good]] = 'cycle_unreliable'; good &= cycles <= .3
    status[ids[good]] = 'outside_frozen_pose_search'
    good &= (np.linalg.norm(f - ra, axis=1) <= 2) & (np.linalg.norm(r - sb, axis=1) <= 2)
    status[ids[good]] = 'refined_patch_unobservable'
    good &= _inside(f, refdist) & _inside(back, srcdist) & _inside(r, srcdist) & _inside(again, refdist)
    status[ids[good]] = 'measured'; keep = np.flatnonzero(good)
    return {'src': sb[keep], 'ref': f[keep], 'reverse_src': r[keep], 'reverse_ref': ra[keep],
            'reference_indices': ids[keep].astype(np.int32), 'cycles': cycles[keep]}, report()
