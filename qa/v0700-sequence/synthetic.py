"""Generated fixed-camera sequences with exact truth, for testing the harness itself.

They check that the measurements measure what they say. They are drawn shapes
on a drawn background, so a pass here says nothing about real photographs.
Usage: synthetic.py SRC   writes one folder per kind in the source-sequence format.
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bundle

KINDS = ('single', 'passerby', 'crossing', 'shadow', 'pan', 'inplace', 'busy')
MAIN, OTHER, IGNORE = 1, 2, 255


def background(rng, height, width):
    y, x = np.indices((height, width), np.float32)
    texture = cv2.GaussianBlur(rng.normal(0, 1, (height, width, 3)).astype(np.float32), (0, 0), 3) * 60
    ramp = np.stack([95 + x * .12, 120 + y * .15, 135 - x * .05 + y * .05], -1)
    ground = (y > height * .78)[..., None] * np.array([25, 10, -30], np.float32)
    return np.clip(ramp + texture + ground, 0, 255)


def make(kind, seed=0, size=(240, 384), count=24, noise=2.):
    """Returns frames, per-frame label maps, the empty scene and labels.json content."""
    if kind not in KINDS:
        raise ValueError(kind)
    rng = np.random.default_rng(seed)
    height, width = size
    wide = background(rng, height, width + 8 * count)
    scene = wide[:, :width]
    floor = round(height * .78)
    frames, labels = [], []
    for index in range(count):
        t = index / (count - 1)
        plate = wide[:, index * 8:index * 8 + width] if kind == 'pan' else scene
        image, label = plate.copy(), np.zeros(size, np.uint8)
        if kind == 'inplace':    # stands, jumps straight up during 40% of the burst, lands on the same spot
            cx, cy = width * .5, floor - height * .16 - height * .3 * max(0., np.sin(np.pi * (t - .4) / .4))
        else:
            cx, cy = width * (.1 + .8 * t), floor - height * .16 - height * .3 * np.sin(np.pi * t)
        centre = (round(cx), round(cy))
        if kind == 'busy':
            # What a real venue adds: foliage that never holds still, a light that blinks, a vehicle far behind.
            leaves = cv2.GaussianBlur(rng.normal(0, 1, (round(height * .3), round(width * .22), 3)).astype(np.float32), (0, 0), 2) * 48
            image[:leaves.shape[0], :leaves.shape[1]] += leaves
            label[:leaves.shape[0], :leaves.shape[1]] = IGNORE
            lamp = (slice(round(height * .5), round(height * .5) + 8), slice(width - 14, width - 6))
            if index // 3 % 2:
                image[lamp] = (250, 240, 200)
            label[lamp] = IGNORE
            vx = round(width * (1.05 - .75 * t))
            box = (vx, round(height * .62)), (vx + round(width * .2), round(height * .62) + round(height * .11))
            cv2.rectangle(image, *box, (225, 225, 230), -1)
            cv2.rectangle(label, *box, OTHER, -1)
        if kind in ('shadow', 'busy'):
            shade = np.zeros(size, np.uint8)
            cv2.ellipse(shade, (centre[0], floor + 6), (round(height * .09), 4), 0, 0, 360, 1, -1)
            image[shade > 0] *= .55
            label[shade > 0] = IGNORE
        if kind in ('passerby', 'crossing'):
            if kind == 'passerby':   # walks the other way, above the top of the main subject's arc
                ox, oy, half = width * (.85 - .5 * t), height * .1, (7, 14)
            else:                    # a second mover whose path meets the main subject mid-sequence
                ox, oy, half = width * (.15 + .7 * t), height * .18 + height * .05 * np.sin(4 * np.pi * t), (9, 9)
            box = (round(ox) - half[0], round(oy) - half[1]), (round(ox) + half[0], round(oy) + half[1])
            cv2.rectangle(image, *box, (200, 60, 50), -1)
            cv2.rectangle(label, *box, OTHER, -1)
        body = (round(height * .05), round(height * .11))
        board = (centre[0] - round(height * .09), centre[1] + body[1]), (centre[0] + round(height * .09), centre[1] + body[1] + 4)
        for canvas, colours in ((image, ((30, 40, 190), (240, 220, 60))), (label, (MAIN, MAIN))):
            cv2.ellipse(canvas, centre, body, 0, 0, 360, colours[0], -1)
            cv2.rectangle(canvas, *board, colours[1], -1)
        frames.append(np.clip(image + rng.normal(0, noise, image.shape), 0, 255).round().astype(np.uint8))
        labels.append(label)
    expect = {'status': 'done', 'warnings': []}
    if kind == 'pan':
        expect = {'status': 'refused', 'warnings': []}
    if kind == 'inplace':
        expect = {'status': 'any', 'warnings': ['plate_holes']}
    subjects = {str(MAIN): 'main'}
    if kind in ('passerby', 'crossing', 'busy'):
        subjects[str(OTHER)] = 'other'
    return {'frames': frames, 'labels': labels, 'clean': scene.round().astype(np.uint8),
            'meta': {'main': MAIN, 'subjects': subjects, 'expect': expect}}


def write(root, name, scene, label_every=4):
    """Write one sequence; every label_every-th frame gets a label map, as a person would annotate."""
    folder = Path(root) / name
    names = [f'{index:04d}.png' for index in range(len(scene['frames']))]
    labelled = {}
    for index, (frame_name, frame) in enumerate(zip(names, scene['frames'])):
        bundle.write_image(folder / frame_name, frame)
        if index % label_every == label_every // 2:
            bundle.write_image(folder / 'labels' / frame_name, scene['labels'][index])
            labelled[frame_name] = f'labels/{frame_name}'
    bundle.write_image(folder / 'clean.png', scene['clean'])
    (folder / 'labels.json').write_text(json.dumps(dict(scene['meta'], frames=labelled, clean='clean.png'),
                                                   ensure_ascii=False, indent=1), encoding='utf-8')
    return folder


if __name__ == '__main__':
    for position, kind in enumerate(KINDS):
        print(write(sys.argv[1], f'synthetic-{kind}', make(kind, seed=position)))
