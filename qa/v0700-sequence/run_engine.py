"""Run the product engine (sequence_composite.py) on source sequences and write result bundles.

Usage: run_engine.py SRC RESULT [--count 5] [--align] [--earlier-on-top]
Works at preview size (long edge 1600). Until subjects are told apart, all
foreground of a frame is one subject. --align uses the product's alignment for
slightly shaky footage; a frame that cannot be aligned refuses the sequence.
"""
import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT)]
import bundle
import sequence_composite as engine
from imaging import encode, linear


def load(paths, size, align):
    """Yields (linear pixels, valid, 2x3 transform or None) per frame, first frame as reference."""
    reference = None
    for path in paths:
        rgb = bundle.read_rgb(path, size)
        if align and reference is not None:
            from imaging import align_to
            pixels, valid, matrix = align_to(reference, rgb, linear_output=True)
            yield pixels, valid, np.asarray(matrix)[:2].tolist()
        else:
            reference = rgb if reference is None else reference
            yield linear(rgb), np.ones(size, bool), None


def compose(source, target, count=5, align=False, later_on_top=True):
    started = time.perf_counter()
    paths = bundle.frame_paths(source)
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    result = {'version': 1, 'sequence': Path(source).name, 'engine': 'sequence_composite',
              'frames': [p.name for p in paths], 'warnings': []}
    first = bundle.read_rgb(paths[0])
    scale = min(1., engine.ANALYSIS_SIDE / max(first.shape[:2]))
    size = (round(first.shape[0] * scale), round(first.shape[1] * scale))
    analysis = None
    try:
        with tempfile.TemporaryDirectory() as scratch:
            analysis = engine.SequenceAnalysis(scratch, len(paths), size + (3,))
            transforms = {}
            for index, (pixels, valid, matrix) in enumerate(load(paths, size, align)):
                analysis.add(index, pixels, valid)
                if matrix is not None:
                    transforms[str(index)] = matrix
            report = analysis.finish()
        result['warnings'] = report['warnings']
        analysed = time.perf_counter()
        chosen = engine.pick_frames(analysis.masks, count)
        render = engine.SequenceRender(size + (3,), analysis.masks, {i: analysis.masks[i] for i in chosen},
                                       analysis.plate, gains=analysis.gains, later_on_top=later_on_top)
        for index, (pixels, valid, _) in enumerate(load(paths, size, align)):
            render.add(index, pixels, valid)
        output, base, rendered = render.finish()
        bundle.write_image(target / 'base.png', encode(base))
        bundle.write_image(target / 'output.png', encode(output))
        masks = {}
        for index, mask in enumerate(analysis.masks):
            if mask is not None and mask.any():
                masks[str(index)] = f'subject-1/{index:04d}.png'
                bundle.write_image(target / masks[str(index)], mask.astype(np.uint8) * 255)
        result.update(status='done', base='base.png', output='output.png', transforms=transforms,
                      subjects=[{'id': 1, 'name': '', 'default': True, 'kept': True, 'masks': masks}],
                      instances=[{'subject': 1, 'frame': i} for i in (chosen if later_on_top else chosen[::-1])],
                      report={'analysis': report, 'render': rendered},
                      seconds={'analyse': round(analysed - started, 3), 'compose': round(time.perf_counter() - analysed, 3)})
    except engine.SequenceRefused as refusal:
        if analysis is not None:
            result['warnings'] = list(analysis.warnings)
        result.update(status='refused', code=refusal.code, message=str(refusal))
    except ValueError as error:   # alignment and input errors already carry a message for the photographer
        result.update(status='refused', code='error', message=str(error))
    (target / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('source', type=Path)
    parser.add_argument('result', type=Path)
    parser.add_argument('--count', type=int, default=5)
    parser.add_argument('--align', action='store_true')
    parser.add_argument('--earlier-on-top', action='store_true')
    args = parser.parse_args()
    for folder in sorted(p for p in args.source.iterdir() if p.is_dir()):
        outcome = compose(folder, args.result / folder.name, args.count, args.align, not args.earlier_on_top)
        print(folder.name, outcome['status'], outcome.get('message', ''), ' '.join(outcome['warnings']))
