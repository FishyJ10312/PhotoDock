"""Face and closed-eye analysis for group-photo rescue, via the macOS Vision framework.

The Swift helper (native/PhotoDockVisionFaces, built by native/build-vision-faces.sh;
Contents/Helpers in the app bundle) only reads the given originals and prints JSON.
No model files are shipped. Where the helper is missing (another OS, an
unbuilt source checkout), ``available()`` is False and the manual rectangle
workflow stays as it is.

Matching across frames: faces are paired to the main frame's faces by box
overlap after the frames' own alignment, so a person keeps one identity even if
the order Vision reports them changes.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

HELPER_NAME = 'PhotoDockVisionFaces'
TIMEOUT = 120
# Eye height/width from Vision's eye contour. Open adult eyes are typically
# 0.25–0.45; closed or mid-blink eyes fall well below 0.15.
CLOSED_EYE = .15


def helper_path():
    backend = Path(__file__).resolve().parent
    bundled = backend.parent.parent.name == 'Contents' and backend.parent.name == 'Resources'
    location = backend.parent.parent / 'Helpers' if bundled else backend / 'native'
    return location / HELPER_NAME


def available():
    return helper_path().is_file()


def analyse(paths, runner=subprocess.run):
    """Return the helper's per-image results for these original paths (read only)."""
    helper = helper_path()
    if not helper.is_file():
        raise ValueError('这个版本没有系统人脸分析组件，请继续用矩形框选手动替换')
    paths = [str(Path(p)) for p in paths]
    try:
        result = runner([str(helper), json.dumps({'images': paths})],
                        capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired as error:
        raise ValueError('系统人脸分析超时，请减少照片数量后重试') from error
    if result.returncode:
        raise ValueError('系统人脸分析未能完成，可继续手动框选')
    try:
        images = json.loads(result.stdout)['images']
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError('系统人脸分析返回了无效结果，可继续手动框选') from error
    if not isinstance(images, list) or len(images) != len(paths):
        raise ValueError('系统人脸分析返回了无效结果，可继续手动框选')
    return images


def _iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0., min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0., min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.


def eyes_closed(face):
    values = [face[k] for k in ('left_eye', 'right_eye') if isinstance(face.get(k), (int, float))]
    if not values:
        return None
    return min(values) < CLOSED_EYE


def _score(face):
    """Higher is better: open eyes first, then Vision capture quality."""
    closed = eyes_closed(face)
    openness = min([face.get('left_eye', 0) or 0, face.get('right_eye', 0) or 0])
    return (0 if closed else 1, float(face.get('quality', 0) or 0), openness)


def plan(images, min_iou=.3):
    """Group faces across frames by the main frame (index 0).

    Returns one entry per person in the main frame: the main face, which frames
    show the same person, whether the main face has closed eyes, and the best
    source frame. Faces are only matched by position, so frames must already
    be roughly aligned (a burst on a tripod or handheld with small movement).
    """
    if not images or 'faces' not in images[0]:
        raise ValueError('主图无法分析人脸')
    people = []
    for person, face in enumerate(images[0]['faces']):
        candidates = [{'frame': 0, 'face': face}]
        for frame, image in enumerate(images[1:], 1):
            best = max(image.get('faces', []), key=lambda f: _iou(face['box'], f['box']), default=None)
            if best is not None and _iou(face['box'], best['box']) >= min_iou:
                candidates.append({'frame': frame, 'face': best})
        main_closed = eyes_closed(face)
        ranked = sorted(candidates, key=lambda c: _score(c['face']), reverse=True)
        best = ranked[0]
        # Only swap a face when it fixes something: closed (or unreadable) eyes
        # in the main frame and clearly open eyes in a source frame.
        recommend = None
        if main_closed is not False and best['frame'] != 0 and eyes_closed(best['face']) is False:
            recommend = best['frame']
        if main_closed and recommend is None:
            status = 'no_open_source'
        elif recommend is not None:
            status = 'replace'
        elif main_closed is None:
            status = 'unknown'
        else:
            status = 'ok'
        people.append({'person': person, 'box': face['box'], 'main_eyes_closed': main_closed,
                       'frames': [c['frame'] for c in candidates], 'recommended_frame': recommend,
                       'status': status})
    return people


def face_region(box, width, height, margin=.45):
    """Head-and-hair rectangle around a face box, normalised [x0, y0, x1, y1]."""
    x, y, w, h = box
    x0, x1 = x - w * margin, x + w * (1 + margin)
    y0, y1 = y - h * (margin + .25), y + h * (1 + margin * .6)
    return [max(0., x0), max(0., y0), min(1., x1), min(1., y1)]


def analyse_assets(lib, ids):
    """Analyse a burst for group rescue. ids[0] is the main frame. Read-only."""
    if not isinstance(ids, list) or not 2 <= len(ids) <= 10 or len(set(ids)) != len(ids) \
            or not all(isinstance(i, str) for i in ids):
        raise ValueError('闭眼检测请选择 2–10 张同一组连拍，第一张为主图')
    paths = []
    for aid in ids:
        asset = lib.asset(aid)
        if not asset:
            raise ValueError('部分照片不在照片库中，请重新选择')
        paths.append(asset['path'])
    images = analyse(paths)
    for image in images:
        if image.get('error'):
            raise ValueError('无法分析 %s：%s' % (Path(image.get('path', '')).name, image['error']))
    people = plan(images)
    return {'images': [{'width': i.get('width'), 'height': i.get('height'), 'faces': i.get('faces', [])} for i in images],
            'people': people,
            'summary': {'faces': len(people),
                        'closed': sum(1 for p in people if p['main_eyes_closed']),
                        'replaceable': sum(1 for p in people if p['status'] == 'replace'),
                        'no_open_source': sum(1 for p in people if p['status'] == 'no_open_source')}}
