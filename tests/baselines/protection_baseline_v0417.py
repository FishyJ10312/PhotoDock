"""Frozen v0.4.17 protection arithmetic, from the verified source ZIP.

Only the extracted region mask, linear lookup and original Composer expression
are needed for this generated-data comparison. No original photographs.
"""
import numpy as np

def region_mask(height, width, roi, feather):
    x1, y1, x2, y2 = int(roi[0]*width), int(roi[1]*height), int(roi[2]*width), int(roi[3]*height)
    if x2 <= x1 or y2 <= y1:
        raise ValueError('选区在当前分辨率下太小')
    mask = np.zeros((height, width), np.float32)
    radius = min(x2-x1, y2-y1) * feather
    if radius <= 0:
        mask[y1:y2, x1:x2] = 1
    else:
        yy, xx = np.ogrid[:y2-y1, :x2-x1]
        distance = np.minimum(np.minimum(xx, x2-x1-1-xx), np.minimum(yy, y2-y1-1-yy))
        alpha = np.clip(distance / radius, 0, 1).astype(np.float32)
        mask[y1:y2, x1:x2] = alpha * alpha * (3 - 2 * alpha)
    return mask


_SRGB_VALUES = np.arange(256, dtype=np.float32) / 255
_LINEAR_LUT = np.where(_SRGB_VALUES <= .04045, _SRGB_VALUES / 12.92,
                       ((_SRGB_VALUES + .055) / 1.055) ** 2.4)


def linear(rgb):
    # Input decoding is explicitly 8-bit sRGB. A lookup avoids several full-frame
    # floating-point temporaries without changing the transfer function.
    return _LINEAR_LUT[rgb]


def protect_reference(blended, ref, roi, feather):
    h, w = ref.shape[:2]
    mask = region_mask(h, w, roi, feather)[..., None]
    return linear(ref)*mask + blended*(1-mask)
