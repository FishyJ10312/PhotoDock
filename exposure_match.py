"""Per-frame exposure and white-balance matching for continuous long exposure.

Auto exposure and auto white balance drift between burst frames. Before a
frame joins the linear-light mean it is scaled per channel so that its static
background matches the main frame. Gains come from robust medians of the
log ratio over well-exposed pixels valid in both frames; pixels whose
brightness ratio disagrees with the consensus (moving water, people, clouds)
are left out. A frame more than ±1 EV away cannot be matched reliably; it is
reported and left out of the mean instead of brightening or darkening it.
"""
from __future__ import annotations

import numpy as np

STRIDE = 4
LOW, HIGH = .01, .85
MAX_GAIN = 2.0
MIN_FRACTION = .02


def sample(linear_rgb):
    return np.ascontiguousarray(linear_rgb[::STRIDE, ::STRIDE], np.float32)


def channel_gains(reference, frame, valid):
    """reference/frame: sampled linear RGB; valid: sampled bool mask. Returns (gains or None, report)."""
    ok = valid & np.all((reference > LOW) & (reference < HIGH) & (frame > LOW) & (frame < HIGH), axis=-1)
    total = ok.size
    if ok.sum() < max(64, MIN_FRACTION * total):
        return None, {'applied': False, 'reason': '可用的稳定背景太少，未调整'}
    ref, im = reference[ok].astype(np.float64), frame[ok].astype(np.float64)
    ratio = np.log(im.sum(1)) - np.log(ref.sum(1))
    centre = np.median(ratio)
    spread = 1.4826 * np.median(np.abs(ratio - centre))
    keep = np.abs(ratio - centre) <= max(.05, 3 * spread)
    if keep.sum() < 64:
        return None, {'applied': False, 'reason': '可用的稳定背景太少，未调整'}
    gains = np.exp(np.median(np.log(im[keep]) - np.log(ref[keep]), axis=0))
    report = {'gains': [round(float(g), 5) for g in gains], 'samples': int(keep.sum()),
              'ev': round(float(np.log2(gains.mean())), 4)}
    if np.any(gains > MAX_GAIN) or np.any(gains < 1 / MAX_GAIN):
        report.update(applied=False, out_of_range=True, reason='与主图曝光差超过 1 EV，超出自动匹配范围，未参与合成')
        return None, report
    report['applied'] = True
    return gains.astype(np.float32), report


def apply(frame, gains, rows=256):
    inverse = (1 / gains).astype(np.float32)
    for y in range(0, frame.shape[0], rows):
        frame[y:y + rows] *= inverse
    return frame
