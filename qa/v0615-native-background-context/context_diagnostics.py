"""Separate co-visible photometry and motion from occlusion; no RGB edits."""
import numpy as np


def photometry(reference, source, ref_visible, source_visible, box):
    x, y, r, b = box
    a = reference[y:b, x:r].astype(float); c = source[y:b, x:r].astype(float)
    valid = ref_visible[y:b, x:r] & source_visible[y:b, x:r]
    yy, xx = np.indices(valid.shape); discovery = ((xx + x) // 16 + (yy + y) // 16) % 2 == 0
    train = valid & discovery; held = valid & ~discovery
    result = {'co_visible_pixels': int(valid.sum()), 'held_pixels': int(held.sum()),
              'illumination_fit_is_diagnostic_never_applied_to_output': True}
    if valid.any():
        result['raw_gray_MAE'] = float(np.abs(c[valid] - a[valid]).mean())
    if train.sum() < 64 or held.sum() < 64:
        return dict(result, reason='insufficient_co_visible_spatial_pixels')
    design = np.column_stack((c[train], np.ones(int(train.sum()))))
    parameters, _, rank, _ = np.linalg.lstsq(design, a[train], rcond=None)
    if rank < 2:
        return dict(result, reason='flat_photometry_cannot_estimate_gain')
    gain, offset = parameters; residual = np.abs((c[held] * gain + offset) - a[held])
    return dict(result, reason='complete_spatial_photometry_diagnostic', gain=float(gain), offset=float(offset),
                raw_holdout_MAE=float(np.abs(c[held] - a[held]).mean()), fitted_holdout_MAE=float(residual.mean()),
                maximum_fitted_holdout_error=float(residual.max()))


def point_motion(measured, box):
    x, y, r, b = box; src = measured['src']; ref = measured['ref']
    valid = (src[:, 0] >= x) & (src[:, 0] < r) & (src[:, 1] >= y) & (src[:, 1] < b)
    valid &= (ref[:, 0] >= x) & (ref[:, 0] < r) & (ref[:, 1] >= y) & (ref[:, 1] < b)
    vectors = src[valid] - ref[valid]; result = {'all_measured_control_points': int(valid.sum()), 'points_not_filtered_by_model_error': True}
    if len(vectors):
        length = np.linalg.norm(vectors, axis=1)
        result.update(median_vector=np.median(vectors, axis=0).tolist(), median_length=float(np.median(length)),
                      p95_length=float(np.percentile(length, 95)), maximum_length=float(length.max()))
    return result
