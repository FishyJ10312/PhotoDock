"""Engine-independent measurements for time (sequence) composites. Formats: README.md.

Masks are boolean arrays in output coordinates; images are 8-bit RGB. Every
difference is the largest per-channel difference in 8-bit sRGB code values.
The thresholds are the acceptance bars of the 2026-12-01 MVP plan; they are
engineering gates on a fixed test set, not accuracy claims.
"""
import cv2
import numpy as np

RESIDUAL_CODES = 4.     # a pixel outside the kept subjects is clean within this
RESIDUAL_MIN = .995     # share of such pixels that must be clean
SEAM_LIMIT = 8.         # same bar as group_rescue.SEAM_LIMIT
RECALL_MIN = .95
SPACING_CV_MAX = .25
OVERLAP_MAX = .15
MERGED_SHARE = .5       # one predicted subject covering this much of two labelled ones is a merge
IGNORE = 255            # label value for shadows and uncertain edges


def band_radius(shape):
    """Width of the ring just outside a mask; follows the image like the product's feather."""
    return max(2, round(max(shape[:2]) / 500))


def noise_sigma(shape):
    """Blur that hides single-frame noise but not a ghost (as deghost.py scales it)."""
    return max(.8, 1.2 * max(shape[:2]) / 2000)


def code_difference(a, b, sigma=0.):
    a, b = a.astype(np.float32), b.astype(np.float32)
    if sigma:
        a, b = cv2.GaussianBlur(a, (0, 0), sigma), cv2.GaussianBlur(b, (0, 0), sigma)
    return np.abs(a - b).max(axis=-1)


def grow(mask, radius):
    size = 2 * radius + 1
    return cv2.dilate(mask.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))).astype(bool)


def residual(output, reference, kept_masks, sigma=0.):
    """Share of pixels outside every kept instance that equal the reference.

    With a separately shot empty scene as reference this finds ghosts of
    unselected subjects; with the bundle's own base it only finds stray pastes.
    """
    outside = np.ones(output.shape[:2], bool)
    radius = band_radius(output.shape)
    for mask in kept_masks:
        outside &= ~grow(mask, radius)
    if not outside.any():
        return None
    return float((code_difference(output, reference, sigma)[outside] <= RESIDUAL_CODES).mean())


def seam(source, base, mask, others=None):
    """Mean difference between the pasted frame and the base just outside the mask.

    A mask that cuts through a limb, a board or a kept shadow leaves subject
    pixels in the ring, so the value rises with what the viewer would see.
    """
    ring = grow(mask, band_radius(mask.shape)) & ~mask
    if others is not None:
        ring &= ~others
    if not ring.any():
        return None
    return float(code_difference(source, base)[ring].mean())


def recall_precision(predicted, label, subject):
    truth = label == subject
    counted = label != IGNORE
    hit = int((predicted & truth).sum())
    return (hit / max(1, int(truth.sum())),
            hit / max(1, int((predicted & counted).sum())))


def centroid(mask):
    ys, xs = np.nonzero(mask)
    return (float(xs.mean()), float(ys.mean())) if len(xs) else None


def spacing_cv(centroids):
    """Coefficient of variation of the distance between neighbouring instances."""
    if len(centroids) < 3:
        return None
    steps = np.linalg.norm(np.diff(np.asarray(centroids, np.float64), axis=0), axis=1)
    return float(steps.std() / steps.mean()) if steps.mean() > 0 else None


def adjacent_overlap(masks):
    """Largest shared share of the smaller of two neighbouring instances."""
    worst = 0.
    for a, b in zip(masks, masks[1:]):
        smaller = min(int(a.sum()), int(b.sum()))
        if smaller:
            worst = max(worst, float((a & b).sum()) / smaller)
    return worst if len(masks) > 1 else None


def identify(label, main, predictions):
    """Which predicted subject is the labelled main one in this frame, and is it clean?

    Returns (subject id or None, share of the main covered, merged with another labelled subject).
    """
    truth = label == main
    area = int(truth.sum())
    if not area:
        return None, 0., False
    best, share = None, 0.
    for sid, mask in predictions.items():
        covered = float((mask & truth).sum()) / area
        if covered > share:
            best, share = sid, covered
    merged = False
    if best is not None:
        for other in np.unique(label):
            if other in (0, main, IGNORE):
                continue
            theirs = label == other
            merged |= float((predictions[best] & theirs).sum()) / int(theirs.sum()) >= MERGED_SHARE
    return best, share, merged


def switched(label, main, mask):
    """True when a kept mask sits more on another labelled subject than on the main one."""
    on_main = int((mask & (label == main)).sum())
    others = [int((mask & (label == other)).sum()) for other in np.unique(label) if other not in (0, main, IGNORE)]
    return bool(others) and max(others) > on_main


def simulated_stroke(mask, coverage=.6, points=12):
    """A fixed rough smear along the subject's long axis, for replaying 涂抹识别.

    Returns (points, radius) in 0–1 image coordinates, the units brush_mask.py
    uses. Deterministic: no random jitter, so two runs replay the same smear.
    """
    ys, xs = np.nonzero(mask)
    if len(xs) < 2:
        raise ValueError('mask too small for a stroke')
    h, w = mask.shape
    pts = np.stack([xs, ys], 1).astype(np.float64)
    centre = pts.mean(axis=0)
    values, vectors = np.linalg.eigh(np.cov((pts - centre).T))
    axis = vectors[:, int(values.argmax())]
    if axis[np.abs(axis).argmax()] < 0:
        axis = -axis
    along = (pts - centre) @ axis
    span = np.linspace(np.percentile(along, 50 - 50 * coverage), np.percentile(along, 50 + 50 * coverage), points)
    stroke = [[float(np.clip(x / w, 0, 1)), float(np.clip(y / h, 0, 1))] for x, y in centre + span[:, None] * axis]
    across = (pts - centre) @ np.array([-axis[1], axis[0]])
    radius = float(np.clip(.25 * (np.percentile(across, 90) - np.percentile(across, 10)) / max(h, w), .0005, .25))
    return stroke, radius
