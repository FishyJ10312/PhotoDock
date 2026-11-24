"""Native background observations; verification reference is not output main."""
import numpy as np
from imaging import linear, encode
from shared_surfaces import observe, warp_source


def observe_context(rgb, native_anchor_exclusion, base_matrix, unknown_aligned, canonical_allowed, roi):
    """Do not classify an unobserved background pixel as foreground.

    Anchor exclusions are conservative observational roles, independent of
    source foreground removal. New outside-ROI context is candidate evidence,
    not independently certified no-shadow colour. Only frozen base geometry
    is used; no residual or photometric correction is applied to RGB.
    """
    if rgb.dtype != np.uint8 or rgb.shape[:2] != native_anchor_exclusion.shape:
        raise ValueError('native RGB and separately frozen anchor exclusion required')
    pixels, excluded, _, valid, matrix = warp_source(linear(rgb), native_anchor_exclusion,
        np.zeros(rgb.shape[:2], bool), base_matrix, np.eye(3), rgb.shape[:2])
    if unknown_aligned.shape != valid.shape:
        raise ValueError('unknown observation role must use frozen reference coordinates')
    visible = valid & ~excluded & ~unknown_aligned
    x, y, r, b = roi
    if canonical_allowed.shape != (b - y, r - x):
        raise ValueError('canonical colour-role shape mismatch')
    visible[y:b, x:r] &= canonical_allowed
    encoded = encode(pixels)
    observed = observe(encoded, visible, unknown_aligned | excluded)
    return {'observation': observed, 'pixels': pixels, 'rgb': encoded,
            'candidate_visible': visible, 'native_valid': valid, 'anchor_exclusion': excluded,
            'composed_base': matrix,
            'source_foreground_classification_changed': False,
            'new_context_not_certified_clean_colour': True}
