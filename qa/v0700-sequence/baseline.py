"""Naive reference compositor: the number the real engine has to beat.

Median plate, thresholded difference, nearest-centroid tracks, hard paste. It
has no alignment, no person model, no shadow handling and no handheld check,
and it is not product code. It exists so the harness can be run end to end
before the engine lands, and so later results have a baseline beside them.
Usage: baseline.py SRC RESULT [--count 5] [--side 1600]
"""
import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bundle
import seqmetrics as m


def plate_of(frames):
    stack = np.stack(frames)
    plate = np.empty(frames[0].shape, np.uint8)
    for y in range(0, plate.shape[0], 64):
        plate[y:y + 64] = np.median(stack[:, y:y + 64], axis=0)
    return plate


def components(frame, plate):
    sigma = m.noise_sigma(frame.shape)
    difference = m.code_difference(frame, plate, sigma)
    moving = (difference > max(12., 4 * float(np.percentile(difference, 75)))).astype(np.uint8)
    radius = m.band_radius(frame.shape)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1,) * 2)
    moving = cv2.morphologyEx(cv2.morphologyEx(moving, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)), cv2.MORPH_CLOSE, kernel)
    count, labels, stats, centres = cv2.connectedComponentsWithStats(moving, 8)
    least = max(30, round(.0002 * moving.size))
    return [{'mask': labels == i, 'centre': centres[i], 'area': int(stats[i, cv2.CC_STAT_AREA])}
            for i in range(1, count) if stats[i, cv2.CC_STAT_AREA] >= least]


def link(per_frame):
    """Greedy nearest-centroid tracks; a track may skip up to two frames."""
    tracks = []
    for frame, found in enumerate(per_frame):
        free = [t for t in tracks if frame - t['last'] <= 3]
        for item in sorted(found, key=lambda c: -c['area']):
            def cost(track):
                prior = track['items'][track['last']]
                ratio = max(prior['area'], item['area']) / min(prior['area'], item['area'])
                gate = 3 * np.sqrt(prior['area']) * (frame - track['last'])
                distance = float(np.linalg.norm(prior['centre'] - item['centre']))
                return distance if ratio <= 3 and distance <= gate else None
            scored = [(cost(t), i) for i, t in enumerate(free)]
            scored = [(c, i) for c, i in scored if c is not None]
            if scored:
                track = free.pop(min(scored)[1])
            else:
                track = {'items': {}, 'last': frame}
                tracks.append(track)
            track['items'][frame] = item
            track['last'] = frame
    return [t['items'] for t in tracks if len(t['items']) >= 3]


def travel(items):
    centres = np.array([items[f]['centre'] for f in sorted(items)])
    return float(np.linalg.norm(np.diff(centres, axis=0), axis=1).sum())


def pick(items, count):
    """Frames at equal distance along the path, dropping neighbours that overlap too much."""
    order = sorted(items)
    centres = np.array([items[f]['centre'] for f in order])
    along = np.concatenate([[0.], np.cumsum(np.linalg.norm(np.diff(centres, axis=0), axis=1))])
    chosen = []
    for target in np.linspace(0, along[-1], min(count, len(order))):
        frame = order[int(np.abs(along - target).argmin())]
        if frame in chosen:
            continue
        if chosen:
            a, b = items[chosen[-1]]['mask'], items[frame]['mask']
            if (a & b).sum() / max(1, min(a.sum(), b.sum())) > m.OVERLAP_MAX:
                continue
        chosen.append(frame)
    return chosen


def compose(source, target, count=5, side=1600):
    started = time.perf_counter()
    paths = bundle.frame_paths(source)
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    result = {'version': 1, 'sequence': Path(source).name, 'engine': 'naive-baseline',
              'frames': [p.name for p in paths], 'warnings': []}
    first = bundle.read_rgb(paths[0])
    scale = min(1., side / max(first.shape[:2]))
    size = (round(first.shape[0] * scale), round(first.shape[1] * scale))
    frames = [bundle.read_rgb(p, size) for p in paths]
    plate = plate_of(frames)
    tracks = link([components(frame, plate) for frame in frames])
    analysed = time.perf_counter()
    if not tracks:
        result.update(status='refused', message='没有识别到运动主体，请确认连拍里有物体在固定背景前移动。')
    else:
        tracks.sort(key=travel, reverse=True)
        chosen = pick(tracks[0], count)
        output = plate.astype(np.float32)
        for frame in chosen:
            alpha = cv2.GaussianBlur(m.grow(tracks[0][frame]['mask'], 1).astype(np.float32), (0, 0), 1.)[..., None]
            output = output * (1 - alpha) + frames[frame].astype(np.float32) * alpha
        bundle.write_image(target / 'base.png', plate)
        bundle.write_image(target / 'output.png', output.round().astype(np.uint8))
        subjects = []
        for sid, items in enumerate(tracks, 1):
            masks = {}
            for frame, item in sorted(items.items()):
                masks[str(frame)] = f'subject-{sid}/{frame:04d}.png'
                bundle.write_image(target / masks[str(frame)], item['mask'].astype(np.uint8) * 255)
            subjects.append({'id': sid, 'name': '', 'default': sid == 1, 'kept': sid == 1, 'masks': masks})
        result.update(status='done', base='base.png', output='output.png', subjects=subjects,
                      instances=[{'subject': 1, 'frame': frame} for frame in chosen])
    result['seconds'] = {'analyse': round(analysed - started, 3), 'compose': round(time.perf_counter() - analysed, 3)}
    (target / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('source', type=Path)
    parser.add_argument('result', type=Path)
    parser.add_argument('--count', type=int, default=5)
    parser.add_argument('--side', type=int, default=1600)
    args = parser.parse_args()
    for folder in sorted(p for p in args.source.iterdir() if p.is_dir()):
        outcome = compose(folder, args.result / folder.name, args.count, args.side)
        print(folder.name, outcome['status'], outcome.get('message', ''))
