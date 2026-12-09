"""Cut a fixed-camera video into a burst-like source sequence, with provenance.

Usage: extract_frames.py VIDEO SRC/<name> --start 2.0 --duration 1.5 --count 30
           --url <page> --author <name> --licence "Pexels License"
Writes NNNN.png at native size plus source.json (video SHA-256, picked frame
numbers, per-frame SHA-256, licence). The video and the frames stay outside Git.
Video frames are compressed and motion-blurred, unlike a RAW burst: results on
them guide development and are not acceptance evidence.
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bundle


def extract(video, target, start=0., duration=None, count=30, **provenance):
    capture = cv2.VideoCapture(str(video))
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        total = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if not capture.isOpened() or not fps > 0 or total < 1:
            raise ValueError(f'cannot read video: {video}')
        first = min(total - 1, max(0, round(start * fps)))
        last = total - 1 if duration is None else min(total - 1, first + max(0, round(duration * fps) - 1))
        wanted = sorted({int(n) for n in np.linspace(first, last, max(1, min(count, last - first + 1))).round()})
        target = Path(target)
        frames, position = [], 0
        # Decode in order: seeking in compressed video can land on a different frame.
        while position <= wanted[-1]:
            ok, image = capture.read()
            if not ok:
                break
            if position in wanted:
                path = target / f'{len(frames):04d}.png'
                bundle.write_image(path, image[..., ::-1])
                frames.append({'file': path.name, 'video_frame': position, 'sha256': bundle.sha256(path)})
            position += 1
    finally:
        capture.release()
    if len(frames) != len(wanted):
        raise ValueError(f'video ended early: wanted {len(wanted)} frames, decoded {len(frames)}')
    record = {'video': Path(video).name, 'video_sha256': bundle.sha256(video), 'fps': round(fps, 4),
              'start_seconds': start, 'duration_seconds': duration, 'frames': frames,
              **{key: value for key, value in provenance.items() if value}}
    (target / 'source.json').write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding='utf-8')
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('video', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('--start', type=float, default=0.)
    parser.add_argument('--duration', type=float)
    parser.add_argument('--count', type=int, default=30)
    for field in ('url', 'author', 'licence'):
        parser.add_argument('--' + field)
    args = parser.parse_args()
    done = extract(args.video, args.target, args.start, args.duration, args.count,
                   url=args.url, author=args.author, licence=args.licence)
    print(f"{len(done['frames'])} frames -> {args.target}")
