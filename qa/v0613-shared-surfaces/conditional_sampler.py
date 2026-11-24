"""Final measured RGB join guard, separate from registration and masks."""
import numpy as np


def codes(value):
    p = np.clip(np.asarray(value, np.float32), 0, 1)
    return np.where(p <= .0031308, 12.92 * p, 1.055 * p ** (1 / 2.4) - .055) * 255


def joint_gate(pixels, eligible, domain, candidate):
    """Check every internal and external requested edge, with no skipped holes."""
    p = np.asarray(pixels); e = np.asarray(eligible, bool); d = np.asarray(domain, bool)
    if p.shape != e.shape + (3,) or candidate.shape != d.shape + (3,):
        raise ValueError('matching observed RGB, source eligibility and domain required')
    result = codes(candidate); maximum = 0.; worst = None; missing = 0; edges = 0
    for axis in (0, 1):
        a = (slice(None, -1), slice(None)) if axis == 0 else (slice(None), slice(None, -1))
        b = (slice(1, None), slice(None)) if axis == 0 else (slice(None), slice(1, None))
        active = d[a] | d[b]
        common = e[(slice(None),) + a] & e[(slice(None),) + b]
        count = common.sum(0, dtype=np.int16)
        missing += int((active & (count < 3)).sum()); edges += int(active.sum())
        average_a = np.zeros(p[(0,) + a].shape, np.float32)
        average_b = np.zeros_like(average_a)
        for i in range(len(p)):
            average_a += np.where(common[i, ..., None], p[(i,) + a], 0)
            average_b += np.where(common[i, ..., None], p[(i,) + b], 0)
        average_a /= np.maximum(count, 1)[..., None]
        average_b /= np.maximum(count, 1)[..., None]
        error = np.max(np.abs((result[b] - result[a]) - (codes(average_b) - codes(average_a))), -1)
        error[~active] = 0
        yy, xx = np.unravel_index(error.argmax(), error.shape)
        if float(error[yy, xx]) > maximum:
            maximum = float(error[yy, xx]); worst = {'axis': axis, 'xy': [int(xx), int(yy)]}
    reason = ('joint_lacks_three_actual_views' if missing else
              'actual_joint_exceeds_original_two_code_gate' if maximum > 2 else
              'all_original_internal_and_external_joints_pass')
    return {'accepted': not missing and maximum <= 2, 'reason': reason,
            'missing_three_view_edges': missing, 'joint_edges_measured': edges,
            'maximum_join_codes': maximum, 'worst': worst,
            'output_smoothing_or_colour_adjustment': False}
