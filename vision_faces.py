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
# Eye height/width from Vision's eye contour. Measured on public group-photo
# bursts (2026-11-29, 141 labelled faces): closed and squinting eyes overlap
# between .146 and .154 on the narrower eye, so a single threshold cannot
# separate them. The mean of both eyes below CLOSED_EYE is "closed"; both eyes
# at or above OPEN_EYE is "open"; anything between is "uncertain" and is never
# replaced automatically.
CLOSED_EYE = .17
OPEN_EYE = .22
# A source face must be turned like the main face (radians, Vision head pose),
# or the pasted face would not match the body. Measured 2026-11-29: a whole
# group at 3/4 profile sat at yaw -0.72..-0.84, so the limit is relative to
# the main face, not absolute. Without the main face's pose an absolute limit
# applies. Eyes looking down with a level head are caught by the eye state,
# not by pitch.
MAX_POSE_DIFFERENCE = .25
MAX_SOURCE_PITCH = .35
MAX_SOURCE_YAW = .5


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


def _eyes(face):
    values = [face[k] for k in ('left_eye', 'right_eye') if isinstance(face.get(k), (int, float))]
    return values if len(values) == 2 else None


def eye_state(face):
    """'closed', 'open', 'uncertain' (squint or mid-blink) or None (no landmarks)."""
    eyes = _eyes(face)
    if eyes is None:
        return None
    if sum(eyes) / 2 < CLOSED_EYE:
        return 'closed'
    if min(eyes) >= OPEN_EYE:
        return 'open'
    return 'uncertain'


def eyes_closed(face):
    state = eye_state(face)
    return None if state is None else state == 'closed'


def _pose_ok(face, main=None):
    for key, limit in (('pitch', MAX_SOURCE_PITCH), ('yaw', MAX_SOURCE_YAW)):
        value = face.get(key)
        if not isinstance(value, (int, float)):
            continue
        reference = (main or {}).get(key)
        if isinstance(reference, (int, float)):
            if abs(value - reference) > MAX_POSE_DIFFERENCE:
                return False
        elif abs(value) > limit:
            return False
    return True


def usable_source(face, main=None):
    """Clearly open eyes, and a head turned like the main face (or towards the camera)."""
    return eye_state(face) == 'open' and _pose_ok(face, main)


def _score(face):
    """Higher is better among usable sources: capture quality, then openness."""
    eyes = _eyes(face) or [0, 0]
    return (float(face.get('quality', 0) or 0), min(eyes))


def plan(images, min_iou=.3):
    """Group faces across frames by the main frame (index 0).

    Returns one entry per person in the main frame: which frames show the same
    person, the main face's eye state and a recommendation. Only closed eyes
    are replaced automatically, and only from a frame where the same person has
    clearly open eyes and faces the camera. Squints are reported as uncertain
    with a suggested frame for the photographer to check. Faces are matched by
    position, so frames must already be roughly aligned.
    """
    if not images or 'faces' not in images[0]:
        raise ValueError('主图无法分析人脸')
    people = []
    # Vision returns faces in no fixed order; number people left to right so
    # "第 N 人" stays the same between runs.
    ordered = sorted(images[0]['faces'], key=lambda f: (f['box'][0], f['box'][1]))
    for person, face in enumerate(ordered):
        candidates = []
        for frame, image in enumerate(images[1:], 1):
            best = max(image.get('faces', []), key=lambda f: _iou(face['box'], f['box']), default=None)
            if best is not None and _iou(face['box'], best['box']) >= min_iou:
                candidates.append({'frame': frame, 'face': best})
        state = eye_state(face)
        usable = sorted((c for c in candidates if usable_source(c['face'], face)),
                        key=lambda c: _score(c['face']), reverse=True)
        best = usable[0]['frame'] if usable else None
        recommend = suggest = None
        if state == 'closed':
            recommend = best
            status = 'replace' if best is not None else 'no_open_source'
        elif state == 'uncertain':
            suggest = best
            status = 'uncertain'
        elif state is None:
            suggest = best
            status = 'unknown'
        else:
            status = 'ok'
        people.append({'person': person, 'box': face['box'], 'main_eyes_closed': None if state is None else state == 'closed',
                       'eye_state': state, 'frames': [0] + [c['frame'] for c in candidates],
                       'usable_frames': [c['frame'] for c in usable],
                       'recommended_frame': recommend, 'suggested_frame': suggest, 'status': status})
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
    for image in images:
        for face in image.get('faces', []):
            face['eye_state'] = eye_state(face)
            face['usable_source'] = usable_source(face)
    return {'images': [{'width': i.get('width'), 'height': i.get('height'), 'faces': i.get('faces', [])} for i in images],
            'people': people,
            'summary': {'faces': len(people),
                        'closed': sum(1 for p in people if p['main_eyes_closed']),
                        'replaceable': sum(1 for p in people if p['status'] == 'replace'),
                        'uncertain': sum(1 for p in people if p['status'] == 'uncertain'),
                        'no_open_source': sum(1 for p in people if p['status'] == 'no_open_source')}}
