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
# Large frames are analysed in tiles: about 5 s per 33 MP frame on an M4 Pro.
TIMEOUT = 60
TIMEOUT_PER_IMAGE = 20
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


def analyse(paths, runner=subprocess.run, thumbs=False):
    """Return the helper's per-image results for these original paths (read only).

    ``thumbs``: each face also carries a small base64 JPEG of the face.
    """
    helper = helper_path()
    if not helper.is_file():
        raise ValueError('这个版本没有系统人脸分析组件，请继续用矩形框选手动替换')
    paths = [str(Path(p)) for p in paths]
    try:
        result = runner([str(helper), json.dumps({'images': paths, **({'thumbs': True} if thumbs else {})})],
                        capture_output=True, text=True, timeout=TIMEOUT + TIMEOUT_PER_IMAGE * len(paths))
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


# Relative to the same person across the burst. On a 40-frame A7M5 group
# burst (2026-12-11, ~50 faces) smiling and naturally narrow eyes sat at
# .08-.17 in every frame, so the absolute thresholds above flagged 7 people as
# closed who were not; the real blinks there were all below .6 of that
# person's own median, while normal frame-to-frame variation stayed above .7.
RELATIVE_CLOSED = .6
RELATIVE_OPEN = .85
# Fewer measured frames than this for a person: the absolute thresholds apply.
RELATIVE_MIN_FRAMES = 3
# Burst drift is estimated only from this many faces, and only up to this
# fraction of the frame.
OFFSET_MIN_FACES = 4
MAX_FRAME_OFFSET = .1


def _mean_eyes(face):
    eyes = _eyes(face)
    return None if eyes is None else sum(eyes) / 2


def eye_state(face, baseline=None):
    """'closed', 'open', 'uncertain' (squint or mid-blink) or None (no landmarks).

    ``baseline``: this person's median eye openness across the burst. With
    it, a blink is a drop against the person's own eyes rather than a fixed
    value, so narrow or smiling eyes are not taken for closed ones.
    """
    eyes = _eyes(face)
    if eyes is None:
        return None
    if baseline:
        ratio = sum(eyes) / 2 / baseline
        if ratio < RELATIVE_CLOSED:
            return 'closed'
        if ratio >= RELATIVE_OPEN and min(eyes) / baseline >= RELATIVE_OPEN - .1:
            return 'open'
        return 'uncertain'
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


def usable_source(face, main=None, baseline=None):
    """Clearly open eyes, and a head turned like the main face (or towards the camera)."""
    return eye_state(face, baseline) == 'open' and _pose_ok(face, main)


def _score(face):
    """Higher is better among usable sources: capture quality, then openness."""
    eyes = _eyes(face) or [0, 0]
    return (float(face.get('quality', 0) or 0), min(eyes))


def _centre(face):
    x, y, w, h = face['box']
    return x + w / 2, y + h / 2


def frame_offset(main_faces, faces):
    """Median shift of a frame against the main frame, from nearest face centres.

    A handheld burst drifts: on the 2026-12-11 group burst a later frame sat
    2.3% of the height lower, more than half a back-row face, so plain box
    overlap matched nobody. Faces are compared after removing this shift.
    """
    # Too few faces to tell drift from a different arrangement of people.
    if min(len(main_faces), len(faces)) < OFFSET_MIN_FACES:
        return 0., 0.
    shifts = []
    for face in faces:
        x, y = _centre(face)
        mx, my = min((_centre(m) for m in main_faces), key=lambda c: (c[0] - x) ** 2 + (c[1] - y) ** 2)
        shifts.append((x - mx, y - my))
    xs, ys = sorted(s[0] for s in shifts), sorted(s[1] for s in shifts)
    dx, dy = xs[len(xs) // 2], ys[len(ys) // 2]
    return (dx, dy) if max(abs(dx), abs(dy)) <= MAX_FRAME_OFFSET else (0., 0.)


def _shifted(box, offset):
    return [box[0] - offset[0], box[1] - offset[1], box[2], box[3]]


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
    offsets = [frame_offset(ordered, image.get('faces', [])) for image in images[1:]]
    for person, face in enumerate(ordered):
        candidates = []
        for frame, image in enumerate(images[1:], 1):
            offset = offsets[frame - 1]
            best = max(image.get('faces', []), key=lambda f: _iou(face['box'], _shifted(f['box'], offset)), default=None)
            if best is not None and _iou(face['box'], _shifted(best['box'], offset)) >= min_iou:
                candidates.append({'frame': frame, 'face': best})
        measured = sorted(v for v in [_mean_eyes(face)] + [_mean_eyes(c['face']) for c in candidates] if v)
        baseline = measured[len(measured) // 2] if len(measured) >= RELATIVE_MIN_FRAMES else None
        state = eye_state(face, baseline)
        usable = sorted((c for c in candidates if usable_source(c['face'], face, baseline)),
                        key=lambda c: _score(c['face']), reverse=True)
        best = usable[0]['frame'] if usable else None
        # Per-face labels shown when the photographer picks a source by hand.
        face['eye_state'] = state
        for c in candidates:
            c['face']['eye_state'] = eye_state(c['face'], baseline)
            c['face']['usable_source'] = usable_source(c['face'], face, baseline)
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
        others = [f['box'] for f in ordered if f is not face]
        people.append({'person': person, 'box': face['box'], 'region': person_region(face['box'], others), 'main_eyes_closed': None if state is None else state == 'closed',
                       'eye_state': state, 'eye_baseline': None if baseline is None else round(baseline, 3),
                       'candidates': [{'frame': c['frame'], 'eye_state': c['face']['eye_state'],
                                       'usable': c['face']['usable_source']} for c in candidates],
                       '_faces': {0: face, **{c['frame']: c['face'] for c in candidates}},
                       'frames': [0] + [c['frame'] for c in candidates],
                       'usable_frames': [c['frame'] for c in usable],
                       'recommended_frame': recommend, 'suggested_frame': suggest, 'status': status})
    return people


def face_region(box, width, height, margin=.45):
    """Head-and-hair rectangle around a face box, normalised [x0, y0, x1, y1]."""
    x, y, w, h = box
    x0, x1 = x - w * margin, x + w * (1 + margin)
    y0, y1 = y - h * (margin + .25), y + h * (1 + margin * .6)
    return [max(0., x0), max(0., y0), min(1., x1), min(1., y1)]


# Margins tried, widest first, so a head rectangle stays off neighbouring faces.
# In a packed group (2026-12-11 A7M5 burst) the full margin reached into the
# face of the person standing behind, who had moved between frames: half of
# that face came from the other frame and showed as a broken double.
REGION_MARGINS = (.45, .35, .25, .15, .08)


def _hits(region, box):
    """Does the region reach into the core (middle 60%) of another face box?"""
    x, y, w, h = box
    cx0, cy0, cx1, cy1 = x + .2 * w, y + .2 * h, x + .8 * w, y + .8 * h
    return region[0] < cx1 and region[2] > cx0 and region[1] < cy1 and region[3] > cy0


def person_region(box, others):
    """Widest head rectangle that stays off the other faces in the main frame."""
    for margin in REGION_MARGINS:
        region = face_region(box, 1, 1, margin)
        if not any(_hits(region, other) for other in others):
            return region
    return region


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
    images = analyse(paths, thumbs=True)
    for image in images:
        if image.get('error'):
            raise ValueError('无法分析 %s：%s' % (Path(image.get('path', '')).name, image['error']))
    people = plan(images)
    # Face crops travel once, with the person they show, keyed by frame.
    for person in people:
        faces = person.pop('_faces', {})
        person['thumbs'] = {str(frame): face['thumb'] for frame, face in faces.items()
                            if isinstance(face.get('thumb'), str)}
    for image in images:
        for face in image.get('faces', []):
            face.pop('thumb', None)
            face.setdefault('eye_state', eye_state(face))
            face.setdefault('usable_source', usable_source(face))
    return {'images': [{'width': i.get('width'), 'height': i.get('height'), 'faces': i.get('faces', [])} for i in images],
            'people': people,
            'summary': {'faces': len(people),
                        'closed': sum(1 for p in people if p['main_eyes_closed']),
                        'replaceable': sum(1 for p in people if p['status'] == 'replace'),
                        'uncertain': sum(1 for p in people if p['status'] == 'uncertain'),
                        'no_open_source': sum(1 for p in people if p['status'] == 'no_open_source')}}
