"""Per-frame exposure and white-balance matching for continuous long exposure.

Auto exposure and auto white balance drift between burst frames. Before a
frame joins the linear-light mean it is scaled per channel so that its static
background matches the main frame. Gains come from robust medians of the
log ratio over well-exposed pixels valid in both frames; pixels whose
brightness ratio disagrees with the consensus (moving water, people, clouds)
are left out.

The range is asymmetric. A darker frame (a shorter exposure as the light
fades) is brightened up to 2 EV; more would mostly add its noise. A brighter
frame is darkened up to 1 EV only: it usually means a longer shutter, so
hand shake blurs it, and on public HDR+ bursts admitting +2 EV frames cost
8% of static detail. Its clipped highlights are left out before darkening,
since scaled-down white would turn grey. A frame outside the range (a
bracket, a flash) is reported and left out of the mean instead of
brightening or darkening it.
"""
from __future__ import annotations

import numpy as np

STRIDE = 4
LOW, HIGH = .01, .85
MAX_DARKEN = 2.0    # frame up to 1 EV brighter than the main frame
MAX_BRIGHTEN = 4.0  # frame up to 2 EV darker
CLIP = .98
RANGE_TEXT = '比主图暗 2 EV 以内、亮 1 EV 以内'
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
    if np.any(gains > MAX_DARKEN) or np.any(gains < 1 / MAX_BRIGHTEN):
        report.update(applied=False, out_of_range=True, reason='与主图曝光差超出自动匹配范围（' + RANGE_TEXT + '），未参与合成')
        return None, report
    report['applied'] = True
    return gains.astype(np.float32), report


def unclipped(frame, rows=256):
    """Pixels whose channels are all below clipping; used before darkening a frame."""
    keep = np.empty(frame.shape[:2], bool)
    for y in range(0, frame.shape[0], rows):
        np.less(frame[y:y + rows].max(axis=-1), CLIP, out=keep[y:y + rows])
    return keep


def apply(frame, gains, rows=256):
    inverse = (1 / gains).astype(np.float32)
    for y in range(0, frame.shape[0], rows):
        frame[y:y + rows] *= inverse
    return frame
