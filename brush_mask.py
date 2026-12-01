"""Confirmed per-source brush exclusions, rasterized only at processing size.

Coordinates refer to EXIF-oriented source images, never to the aligned main
image. Strokes describe user intent, not detector confidence or generated RGB.
"""
from __future__ import annotations

import math
import re

import cv2
import numpy as np

MAX_STROKES = 400
MAX_POINTS = 12000
MAX_STROKE_POINTS = 2000
MIN_RADIUS = .0005
MAX_RADIUS = .25


def _number(value, low, high):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def validate_brush(value, ids):
    """Return an owned, canonical snapshot; never retain caller-owned lists."""
    if value is None:
        return None
    required = {'version', 'confirmed', 'reference_id', 'selection_ids', 'frames'}
    if not isinstance(value, dict) or set(value) not in (required, required | {'tracking'}):
        raise ValueError('画笔参数不完整或包含未知字段，请重新确认选区')
    tracking = value.get('tracking')
    if 'tracking' in value:
        if (not isinstance(tracking, dict) or set(tracking) != {'id', 'seed_sha256'}
                or not isinstance(tracking['id'], str) or not re.fullmatch(r'[0-9a-f]{32}', tracking['id'])
                or not isinstance(tracking['seed_sha256'], str) or not re.fullmatch(r'[0-9a-f]{64}', tracking['seed_sha256'])):
            raise ValueError('追踪引用无效，请重新追踪并确认')
    if type(value['version']) is not int or value['version'] != 1:
        raise ValueError('画笔选区版本不支持，请重新涂选')
    if value['confirmed'] is not True:
        raise ValueError('请先确认画笔选区，再开始移除')
    if value['reference_id'] != ids[0] or value['selection_ids'] != ids:
        raise ValueError('主图、选片或顺序已变化，请重新确认画笔选区')
    if not isinstance(value['selection_ids'], list) or not all(isinstance(i, str) for i in value['selection_ids']):
        raise ValueError('画笔选片清单无效')
    frames = value['frames']
    if not isinstance(frames, list) or not (0 if tracking else 1) <= len(frames) <= len(ids):
        raise ValueError('画笔需要至少一张已选照片的涂抹记录')
    seen = set()
    total_strokes = total_points = additions = 0
    saved_frames = []
    for frame in frames:
        if not isinstance(frame, dict) or set(frame) != {'id', 'strokes'}:
            raise ValueError('画笔来源记录无效')
        aid = frame['id']
        if not isinstance(aid, str) or aid not in ids or aid in seen:
            raise ValueError('画笔来源必须是本次选片，且不能重复')
        seen.add(aid)
        strokes = frame['strokes']
        if not isinstance(strokes, list) or not 1 <= len(strokes) <= MAX_STROKES:
            raise ValueError('单张照片的画笔记录为空或过多')
        saved_strokes = []
        for stroke in strokes:
            if not isinstance(stroke, dict) or set(stroke) != {'mode', 'radius', 'points'}:
                raise ValueError('画笔笔触不完整或包含未知字段')
            if stroke['mode'] not in ('add', 'erase'):
                raise ValueError('画笔只支持涂选或擦除选择')
            radius = stroke['radius']
            if not _number(radius, MIN_RADIUS, MAX_RADIUS):
                raise ValueError('画笔半径须为照片短边的 0.05%–25%')
            points = stroke['points']
            if not isinstance(points, list) or not 1 <= len(points) <= MAX_STROKE_POINTS:
                raise ValueError('单次笔触点数无效或过多，请分次涂选')
            copied = []
            for point in points:
                if not isinstance(point, list) or len(point) != 2 or not all(_number(n, 0, 1) for n in point):
                    raise ValueError('画笔坐标须位于照片内')
                copied.append([float(point[0]), float(point[1])])
            total_strokes += 1
            total_points += len(copied)
            if total_strokes > MAX_STROKES or total_points > MAX_POINTS:
                raise ValueError('画笔记录过多，请减少笔触后重新确认')
            additions += stroke['mode'] == 'add'
            saved_strokes.append({'mode': stroke['mode'], 'radius': float(radius), 'points': copied})
        saved_frames.append({'id': aid, 'strokes': saved_strokes})
    if not additions and not tracking:
        raise ValueError('画笔只有擦除记录，请先涂选要移除的位置')
    snapshot = {'version': 1, 'confirmed': True, 'reference_id': ids[0],
                'selection_ids': list(ids), 'frames': saved_frames}
    if tracking:
        snapshot['tracking'] = dict(tracking)
    return snapshot


def rasterize_frame(brush, aid, shape, *, base=None):
    """Rasterize round, hard-exclusion strokes in *this source's* coordinates.

    Radius is a fraction of the short edge. OpenCV's fixed-point coordinates
    retain subpixel centres; at tiny preview scales a stroke covers at least
    one processing pixel. Erasing removes only manual selections, never any
    independent detector mask. This allocates one bounded uint8 source mask.
    """
    h, w = shape[:2]
    if any(type(n) not in (int, np.int32, np.int64) or n <= 0 or n > 4000 for n in (h, w)):
        raise ValueError('画笔处理尺寸无效')
    if base is not None and base.shape != (h, w):
        raise ValueError('传播遮罩与画笔处理尺寸不一致')
    mask = np.zeros((h, w), np.uint8) if base is None else np.asarray(base, dtype=np.uint8).copy()
    if brush is None:
        return mask.astype(bool)
    frames = brush['frames']
    entry = next((frame for frame in frames if frame['id'] == aid), None)
    if entry is None:
        return mask.astype(bool)
    shift = 8
    unit = 1 << shift
    for stroke in entry['strokes']:
        points = np.asarray(stroke['points'], dtype=np.float64)
        points *= np.asarray((w, h), dtype=np.float64)
        fixed = np.rint(points * unit).astype(np.int32).reshape(-1, 1, 2)
        radius = stroke['radius'] * min(h, w)
        thickness = max(1, int(math.ceil(radius * 2)))
        color = 1 if stroke['mode'] == 'add' else 0
        if len(fixed) > 1:
            cv2.polylines(mask, [fixed], False, color, thickness=thickness,
                          lineType=cv2.LINE_8, shift=shift)
        fixed_radius = max(1, int(math.ceil(radius * unit)))
        # Explicit endpoint disks also make single-click marks round.
        for point in (fixed[0, 0], fixed[-1, 0]) if len(fixed) > 1 else (fixed[0, 0],):
            cv2.circle(mask, tuple(int(v) for v in point), fixed_radius, color,
                       thickness=-1, lineType=cv2.LINE_8, shift=shift)
    return mask.astype(bool)


def brush_summary(brush, per_frame):
    """Keep manual work separate from model-recognition reports."""
    return {'version': 1, 'confirmed': True,
            'coordinate_space': 'EXIF-oriented individual source; radius relative to short edge',
            'frame_count': len(per_frame) if brush.get('tracking') else len(brush['frames']),
            'corrected_frame_count': len(brush['frames']) if brush.get('tracking') else None,
            'stroke_count': sum(len(f['strokes']) for f in brush['frames']),
            'point_count': sum(len(s['points']) for f in brush['frames'] for s in f['strokes']),
            'per_frame': per_frame,
            'propagation': ('bidirectional flow; immutable source-bound base plus confirmed corrections'
                            if brush.get('tracking') else 'none; each source uses only its own confirmed strokes'),
            'tracking': brush.get('tracking'),
            'erasing': 'manual selection only; automatic exclusions remain independent',
            'trained_or_generated': False}
