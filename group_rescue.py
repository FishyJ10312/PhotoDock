"""Group-photo rescue: replace chosen regions (usually faces) with real pixels from other frames.

For each replacement the source frame is already globally aligned to the main
frame. Inside a margin around the region we refine a local translation (people
move between burst frames), then match exposure and colour on a ring just
outside the region, so the seam does not show. Only real source pixels are
used: nothing is synthesised, and a region the source does not fully cover is
rejected rather than filled.
"""
from __future__ import annotations

import cv2
import numpy as np

MAX_REPLACEMENTS = 20
MAX_LOCAL_SHIFT = .25  # of the region size
# Mean |source - main| in 8-bit sRGB codes inside the feather band. On the
# 2026-11-29 public group bursts clean swaps measured 1.5-3.8, visible problems
# about 13, and a rough wall that looked fine 6.98.
SEAM_LIMIT = 8.0
# Phase-correlation peak below this means the local shift is a guess.
SHIFT_CONFIDENCE = .2


def validate(replacements, frames, validate_roi):
    if not isinstance(replacements, list) or not 1 <= len(replacements) <= MAX_REPLACEMENTS:
        raise ValueError('请选择 1–%d 处要替换的区域' % MAX_REPLACEMENTS)
    checked = []
    for item in replacements:
        if not isinstance(item, dict) or set(item) - {'roi', 'source', 'person'}:
            raise ValueError('替换区域参数无效')
        source = item.get('source')
        if type(source) is not int or not 1 <= source < frames:
            raise ValueError('每处替换需要指定来源照片（不能是主图）')
        entry = {'roi': validate_roi(item.get('roi')), 'source': source}
        if type(item.get('person')) is int:
            entry['person'] = item['person']
        checked.append(entry)
    return checked


def _box(roi, w, h):
    x1, y1, x2, y2 = int(roi[0] * w), int(roi[1] * h), int(roi[2] * w), int(roi[3] * h)
    if x2 - x1 < 4 or y2 - y1 < 4:
        raise ValueError('替换区域在当前分辨率下太小')
    return x1, y1, x2, y2


def _gray(linear_rgb):
    return np.ascontiguousarray(linear_rgb.mean(-1) ** (1 / 2.2), np.float32)


def local_shift(ref_lin, src_lin, box):
    """Translation (dx, dy) that best maps the source onto the main frame around this box."""
    x1, y1, x2, y2 = box
    h, w = ref_lin.shape[:2]
    mx, my = int((x2 - x1) * .3), int((y2 - y1) * .3)
    X1, Y1, X2, Y2 = max(0, x1 - mx), max(0, y1 - my), min(w, x2 + mx), min(h, y2 + my)
    a, b = _gray(ref_lin[Y1:Y2, X1:X2]), _gray(src_lin[Y1:Y2, X1:X2])
    window = cv2.createHanningWindow((a.shape[1], a.shape[0]), cv2.CV_32F)
    (dx, dy), response = cv2.phaseCorrelate(b, a, window)
    limit = MAX_LOCAL_SHIFT * max(x2 - x1, y2 - y1)
    if response < .05 or abs(dx) > limit or abs(dy) > limit:
        return 0., 0., float(response)
    return float(dx), float(dy), float(response)


def _ring(box, w, h, width):
    x1, y1, x2, y2 = box
    outer = np.zeros((h, w), bool)
    outer[max(0, y1 - width):min(h, y2 + width), max(0, x1 - width):min(w, x2 + width)] = True
    inner = np.zeros((h, w), bool)
    inner[y1:y2, x1:x2] = True
    return outer & ~inner


def replace_regions(ref_lin, sources, replacements, feather, region_mask, encode, unaligned=()):
    """ref_lin: main frame, linear float32. sources: {index: (linear float32, valid bool)}.

    ``unaligned``: source indices whose whole-frame alignment failed (for
    example a plain studio backdrop); only the local shift places them, and
    every region taken from them is marked for review.
    """
    h, w = ref_lin.shape[:2]
    out = ref_lin.copy()
    reports = []
    for item in replacements:
        src, valid = sources[item['source']]
        box = _box(item['roi'], w, h)
        dx, dy, response = local_shift(ref_lin, src, box)
        if dx or dy:
            matrix = np.float32([[1, 0, dx], [0, 1, dy]])
            src = cv2.warpAffine(src, matrix, (w, h), flags=cv2.INTER_LINEAR)
            valid = cv2.warpAffine(valid.astype(np.float32), matrix, (w, h), flags=cv2.INTER_LINEAR) > .999
        x1, y1, x2, y2 = box
        if not valid[y1:y2, x1:x2].all():
            raise ValueError('第 %d 张来源图未覆盖整个替换区域，请调整选区或换一张来源' % (item['source'] + 1))
        ring = _ring(box, w, h, max(3, int(.08 * max(x2 - x1, y2 - y1)))) & valid
        gains = np.ones(3, np.float32)
        if ring.sum() >= 32:
            r, s = ref_lin[ring], src[ring]
            usable = np.all((r > .005) & (r < .95) & (s > .005) & (s < .95), axis=1)
            if usable.sum() >= 32:
                g = np.exp(np.median(np.log(r[usable]) - np.log(s[usable]), axis=0))
                gains = np.clip(g, .5, 2.).astype(np.float32)
        patch = src[y1:y2, x1:x2] * gains
        mask = region_mask(h, w, item['roi'], feather)[y1:y2, x1:x2, None]
        out[y1:y2, x1:x2] = patch * mask + out[y1:y2, x1:x2] * (1 - mask)
        # Seam check: where the feather blends source into main frame, the two
        # must already agree, otherwise the transition shows as a halo.
        transition = (mask[..., 0] > .05) & (mask[..., 0] < .95)
        seam = None
        if transition.any():
            a = encode(patch[transition][None]).astype(np.int16)
            b = encode(ref_lin[y1:y2, x1:x2][transition][None]).astype(np.int16)
            seam = float(np.abs(a - b).mean())
        review = []
        if seam is not None and seam > SEAM_LIMIT:
            review.append('seam')
        if response < SHIFT_CONFIDENCE:
            review.append('low_shift_confidence')
        if item['source'] in unaligned:
            review.append('global_alignment_failed')
        reports.append({'source': item['source'], 'roi': item['roi'], **({'person': item['person']} if 'person' in item else {}),
                        'local_shift_px': [round(dx, 2), round(dy, 2)], 'shift_confidence': round(response, 3),
                        'gains': [round(float(v), 4) for v in gains],
                        'seam_codes': None if seam is None else round(seam, 2),
                        'seam_ok': None if seam is None else seam <= SEAM_LIMIT,
                        'review': review})
    return out, reports
