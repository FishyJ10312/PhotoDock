"""Bounded native neighbourhoods seeded by existing confirmed tiny people.

Original masks, detector pool and refinements are never replaced. Extra boxes
need the same local semantic refinement as the existing path. This helper is
inference-agnostic; callers supply the existing detector/probability functions.
"""
from numbers import Integral

import numpy as np

from person_context import valid_box, valid_crop, body_coverage, person_context_crop
from small_people import merge_small_boxes, refinement_crop, refinement_mask

MAX_WINDOWS = 4
WINDOW_SIDE = 768
MAX_LOCAL_BOXES = 64
MAX_NEW_REFINEMENTS = 8
MAX_SEED_HEIGHT = 100


def _shape(height, width):
    return (isinstance(height, Integral) and not isinstance(height, (bool, np.bool_))
            and isinstance(width, Integral) and not isinstance(width, (bool, np.bool_))
            and height > 0 and width > 0)


def confirmed_seed(probability, box, crop, height, width):
    """Existing <=160px compact-fill proof, restricted to full <=100px bodies."""
    clean = valid_box(box, height, width)
    if (clean is None or not valid_crop(crop, height, width)
            or not isinstance(probability, np.ndarray) or probability.ndim != 2
            or not np.issubdtype(probability.dtype, np.floating)
            or not np.isfinite(probability).all()
            or (probability < 0).any() or (probability > 1).any()):
        return None
    x, y, bw, bh, score = clean
    x0, y0, x1, y1 = crop
    if (probability.shape != (y1-y0, x1-x0) or not 8 <= bh <= MAX_SEED_HEIGHT
            or bw < 3 or score < .4 or x < x0 or y < y0
            or x+bw > x1 or y+bh > y1):
        return None
    gate = np.zeros(probability.shape, bool)
    a, b = max(0, int(x-bw*.12)-x0), max(0, int(y-bh*.08)-y0)
    c, d = min(x1-x0, int(x+bw*1.12)-x0), min(y1-y0, int(y+bh*1.08)-y0)
    gate[b:d, a:c] = True
    candidate = (probability > .2) & gate
    a, b = max(0, int(x)-x0), max(0, int(y)-y0)
    c, d = min(x1-x0, int(x+bw+1)-x0), min(y1-y0, int(y+bh+1)-y0)
    core = candidate[b:d, a:c]
    return clean if core.size and core.mean() >= .15 else None


def native_windows(seeds, height, width):
    """Greedy new-anchor coverage/density with deterministic geometry tie-breaks."""
    if not _shape(height, width) or not isinstance(seeds, (list, tuple)):
        return []
    unique = {}
    for raw in seeds[:48]:
        box = valid_box(raw, height, width)
        if box is not None and 8 <= box[3] <= MAX_SEED_HEIGHT and box[2] >= 3 and box[4] >= .4:
            unique[box] = box
    points = [(x+bw/2, y+bh/2, score) for x, y, bw, bh, score in unique]
    candidates = set()
    for x, y, _ in points:
        x0 = max(0, min(width-WINDOW_SIDE, round(x-WINDOW_SIDE/2)))
        y0 = max(0, min(height-WINDOW_SIDE, round(y-WINDOW_SIDE/2)))
        candidates.add((x0, y0, min(width, x0+WINDOW_SIDE), min(height, y0+WINDOW_SIDE)))
    chosen, uncovered = [], set(range(len(points)))
    while candidates and uncovered and len(chosen) < MAX_WINDOWS:
        scores = []
        for region in candidates:
            x0, y0, x1, y1 = region
            inside = {i for i, (x, y, _) in enumerate(points)
                      if x0+24 <= x < x1-24 and y0+24 <= y < y1-24}
            scores.append((-len(inside & uncovered), -len(inside),
                           -sum(points[i][2] for i in inside), y0, x0, region, inside))
        scores.sort(key=lambda row: row[:5])
        best = scores[0]
        if best[0] == 0:
            break
        chosen.append(best[5])
        uncovered -= best[6]
        candidates.remove(best[5])
    return chosen


def mapped_boxes(boxes, crop, height, width):
    """Reject clipped/internal-cut boxes before adding them to a separate pool."""
    if not valid_crop(crop, height, width) or not isinstance(boxes, (list, tuple, np.ndarray)):
        return [], 0
    if isinstance(boxes, np.ndarray) and boxes.ndim != 2:
        return [], 0
    x0, y0, x1, y1 = crop
    selected = []
    for raw in boxes[:MAX_LOCAL_BOXES]:
        local = valid_box(raw, y1-y0, x1-x0)
        if local is None:
            continue
        x, y, bw, bh, score = local
        if not 8 <= bh <= MAX_SEED_HEIGHT or bw < 3 or score < .3:
            continue
        if (x0 and x < 1) or (y0 and y < 1):
            continue
        if (x1 < width and x+bw > x1-x0-1) or (y1 < height and y+bh > y1-y0-1):
            continue
        mapped = [x+x0, y+y0, bw, bh, score]
        if valid_box(mapped, height, width) is not None:
            selected.append(mapped)
    return selected, max(0, len(boxes)-MAX_LOCAL_BOXES)


def append_neighborhood(rgb, excluded, strong, seeds, detect, probability, *, context_remaining):
    """Only OR real refined source samples; share remaining original wide budget."""
    if (not isinstance(rgb, np.ndarray) or rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8
            or not isinstance(excluded, np.ndarray) or excluded.ndim != 2 or excluded.dtype != bool
            or not isinstance(strong, np.ndarray) or strong.dtype != bool or strong.shape != excluded.shape
            or rgb.shape[:2] != excluded.shape or type(context_remaining) is not int
            or not 0 <= context_remaining <= 8):
        raise ValueError('小人物邻域的采样或预算无效')
    h, w = excluded.shape
    windows = native_windows(seeds, h, w)
    stats = dict(window_calls=0, refinement_calls=0, wide_context_calls=0, added_source_pixels=0,
                 detector_boxes_over_limit=0, new_pool_boxes=0, skipped_old_covered=0,
                 confirmed_fine_boxes=0, original_seed_boxes=len(seeds) if isinstance(seeds, (list, tuple)) else 0)
    boxes = []
    for region in windows:
        x0, y0, x1, y1 = region
        stats['window_calls'] += 1
        mapped, limited = mapped_boxes(detect(rgb[y0:y1, x0:x1]), region, h, w)
        boxes.extend(mapped)
        stats['detector_boxes_over_limit'] += limited
    if not boxes:
        return stats, []
    # Independent pool: never rerun NMS over, replace, or discard original boxes.
    selected, _ = merge_small_boxes(boxes, h, w)
    stats['new_pool_boxes'] = len(selected)
    priors = [(box, body_coverage(excluded, box, (0, 0, w, h), h, w)) for box in selected]
    confirmed = {}
    for box, prior in priors:
        if prior is None or prior >= .85:
            stats['skipped_old_covered'] += 1
            continue
        if stats['refinement_calls'] >= MAX_NEW_REFINEMENTS:
            break
        region = refinement_crop(box, h, w)
        x0, y0, x1, y1 = region
        stats['refinement_calls'] += 1
        local = probability(rgb[y0:y1, x0:x1])
        refined = refinement_mask(local, box, region)
        target = excluded[y0:y1, x0:x1]
        stats['added_source_pixels'] += int((refined & ~target).sum())
        target |= refined
        strong[y0:y1, x0:x1] |= (local > .6) & refined
        seed = confirmed_seed(local, box, region, h, w)
        if seed is not None:
            confirmed[seed] = list(seed)
        context = (person_context_crop(box, refined, region, h, w)
                   if stats['refinement_calls'] < MAX_NEW_REFINEMENTS
                   and stats['wide_context_calls'] < context_remaining else None)
        if context is not None:
            cx0, cy0, cx1, cy1 = context
            stats['refinement_calls'] += 1
            stats['wide_context_calls'] += 1
            wider = probability(rgb[cy0:cy1, cx0:cx1])
            extra = refinement_mask(wider, box, context)
            target = excluded[cy0:cy1, cx0:cx1]
            stats['added_source_pixels'] += int((extra & ~target).sum())
            target |= extra
            strong[cy0:cy1, cx0:cx1] |= (wider > .6) & extra
            seed = confirmed_seed(wider, box, context, h, w)
            if seed is not None:
                confirmed[seed] = list(seed)
    stats['confirmed_fine_boxes'] = len(confirmed)
    return stats, list(confirmed.values())
