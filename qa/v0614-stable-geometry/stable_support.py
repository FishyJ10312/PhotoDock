"""Deterministic nearest-anchor authorization, including *all* boundary ties."""
import cv2
import numpy as np

REVISION = 'exact-tiled-all-anchor-ties-v2'


def label_points(points, training, labels, hulls):
    p = np.asarray(points, np.float32); anchors = np.asarray(training, np.float32)
    labels = np.asarray(labels, np.int32); out = np.full(len(p), -1, np.int16)
    if len(anchors) < 3:
        return out
    # The pinned FLANN implementation can omit tied nearer points even with
    # checks=-1; a distant kth result is not a completeness certificate. Use
    # exact distances to EVERY anchor, bounded to one 1024-query tile.
    anchors = anchors.astype(np.float64)
    for start in range(0, len(p), 1024):
        piece = p[start:start + 1024]; query = piece.astype(np.float64)
        distance = (query[:, None, 0] - anchors[None, :, 0]) ** 2
        distance += (query[:, None, 1] - anchors[None, :, 1]) ** 2
        third = np.partition(distance, 2, axis=1)[:, 2]
        value = labels[np.argmin(distance, axis=1)]
        conflict = (value < 0) | np.any((distance <= third[:, None] + 1e-6) & (labels[None] != value[:, None]), axis=1)
        for row in np.flatnonzero(~conflict):
            which = int(value[row]); xy = piece[row]
            if cv2.pointPolygonTest(hulls[which], (float(xy[0]), float(xy[1])), False) >= 0:
                out[start + row] = which
    return out


def support_at(fields, points, *, accepted_only=True):
    if not fields.get('models'):
        return np.full(len(points), -1, np.int16)
    labels = label_points(points, fields['training_points'], fields['training_labels'],
                          [np.asarray(h, np.float32).reshape(-1, 1, 2) for h in fields['hulls']])
    if accepted_only:
        accepted = [j for j, p in enumerate(fields['models']) if p['accepted']]
        labels[~np.isin(labels, accepted)] = -1
    return labels
