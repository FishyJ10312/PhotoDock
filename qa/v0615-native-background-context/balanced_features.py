"""Keep every cropped observation when adding real outside context."""
import numpy as np
from shared_surfaces import observe


def combine_observations(full, cropped, roi):
    x, y, r, b = roi
    points = np.asarray(full['points'], np.float32)
    outside = (points[:, 0] < x) | (points[:, 0] >= r) | (points[:, 1] < y) | (points[:, 1] >= b)
    inside_points = np.asarray(cropped['points'], np.float32) + np.array([x, y], np.float32)
    output = dict(full)
    output['points'] = np.vstack((inside_points, points[outside])).astype(np.float32)
    chunks = [a for a in [cropped.get('descriptors'), None if full.get('descriptors') is None else full['descriptors'][outside]] if a is not None and len(a)]
    output['descriptors'] = np.vstack(chunks) if chunks else None
    output['footprints'] = np.concatenate((cropped['footprints'], full['footprints'][outside]))
    output['stream'] = np.r_[np.zeros(len(inside_points), np.int8), np.ones(int(outside.sum()), np.int8)]
    return output


def observe_balanced(rgb, full, roi):
    x, y, r, b = roi
    visible = full['visible'][y:b, x:r]
    cropped = observe(rgb[y:b, x:r], visible, ~visible)
    return cropped, combine_observations(full, cropped, roi)
