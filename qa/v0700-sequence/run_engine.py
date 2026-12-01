"""Run the product engine (sequence_composite.py, sequence_subjects.py) on source sequences and write result bundles.

Usage: run_engine.py SRC RESULT [--count 5] [--align] [--earlier-on-top] [--empty] [--no-shadows] [--keep 1,2]
Works at preview size (long edge 1600). Subject 1, the most prominent mover, is
kept unless --keep names others. --empty uses the sequence's clean.png as the
background plate, as a photographer's separate empty shot would be. --align
uses the product's alignment for slightly shaky footage; a frame that cannot be
aligned refuses the sequence. A refused sequence still gets its analysis
report, subject list and timings, so the reason can be checked.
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
from sequence_subjects import Subjects

MASKED_SUBJECTS = 8     # the bundle carries masks for this many subjects, most prominent first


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


def compose(source, target, count=5, align=False, later_on_top=True, empty=False, shadows=True, keep=(1,)):
    started = time.perf_counter()
    paths = bundle.frame_paths(source)
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    result = {'version': 1, 'sequence': Path(source).name, 'engine': 'sequence_composite',
              'options': {'count': count, 'align': align, 'later_on_top': later_on_top, 'empty': empty,
                          'shadows': shadows, 'keep': list(keep)},
              'frames': [p.name for p in paths], 'warnings': [], 'report': {}, 'seconds': {}}
    first = bundle.read_rgb(paths[0])
    scale = min(1., engine.ANALYSIS_SIDE / max(first.shape[:2]))
    size = (round(first.shape[0] * scale), round(first.shape[1] * scale))
    analysis = subjects = None
    try:
        with tempfile.TemporaryDirectory() as scratch:
            analysis = engine.SequenceAnalysis(scratch, len(paths), size + (3,))
            transforms = {}
            for index, (pixels, valid, matrix) in enumerate(load(paths, size, align)):
                analysis.add(index, pixels, valid)
                if matrix is not None:
                    transforms[str(index)] = matrix
            if empty:
                labels = bundle.load_labels(source)
                if not labels or not labels['clean']:
                    raise ValueError('这组序列没有空场照片')
                analysis.add_empty(linear(bundle.read_rgb(labels['clean'], size)), np.ones(size, bool))
            result['report']['analysis'] = analysis.finish()
        subjects = Subjects(analysis)
        result['report']['subjects'] = subjects.listing()
        result['seconds']['analyse'] = round(time.perf_counter() - started, 3)
        analysed = time.perf_counter()
        subjects.require()
        keep = [sid for sid in keep if sid in subjects.groups]
        if not keep:
            raise ValueError('要保留的主体不在识别结果里')
        # Shadows go beneath every moment, so what may hide a moment is the others without their shadows.
        bodies, kept, tops = subjects.moments(keep), subjects.masks(keep, shadows), subjects.masks(keep, False)
        chosen = engine.pick_frames(bodies, count, tops)
        result['report']['moments'] = {'requested': count, 'found': len(chosen),
                                       'largest_overlap': round(engine.crowding(bodies, chosen, tops), 4)}
        if result['report']['moments']['largest_overlap'] > engine.OVERLAP_MAX:
            result['warnings'].append('moments_overlap')
        render = engine.SequenceRender(size + (3,), analysis.masks, {i: kept[i] for i in chosen},
                                       analysis.plate, gains=analysis.gains, later_on_top=later_on_top,
                                       shadows={i: kept[i] & ~tops[i] for i in chosen})
        for index, (pixels, valid, _) in enumerate(load(paths, size, align)):
            render.add(index, pixels, valid)
        output, base, rendered = render.finish()
        bundle.write_image(target / 'base.png', encode(base))
        bundle.write_image(target / 'output.png', encode(output))
        listed = []
        for sid in list(subjects.groups)[:MASKED_SUBJECTS]:
            masks = {}
            for index in range(len(paths)):
                mask = subjects.mask(sid, index, shadows) if analysis.regions[index] is not None else None
                if mask is not None and mask.any():
                    masks[str(index)] = f'subject-{sid}/{index:04d}.png'
                    bundle.write_image(target / masks[str(index)], mask.astype(np.uint8) * 255)
            listed.append({'id': sid, 'name': '', 'default': sid == 1, 'kept': sid in keep, 'masks': masks})
        result['report']['render'] = rendered
        result.update(status='done', base='base.png', output='output.png', transforms=transforms, subjects=listed,
                      instances=[{'subject': keep[0], 'frame': i} for i in (chosen if later_on_top else chosen[::-1])])
        result['seconds']['compose'] = round(time.perf_counter() - analysed, 3)
    except engine.SequenceRefused as refusal:
        result.update(status='refused', code=refusal.code, message=str(refusal))
    except ValueError as error:   # alignment and input errors already carry a message for the photographer
        result.update(status='refused', code='error', message=str(error))
    if analysis is not None:
        result['warnings'] = list(analysis.warnings) + result['warnings']
    if subjects is not None:
        chosen_subject = result['subjects'][0]['id'] if result.get('instances') else None
        result['warnings'] += [w for w in subjects.warnings(chosen_subject) if w not in result['warnings']]
    (target / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('source', type=Path)
    parser.add_argument('result', type=Path)
    parser.add_argument('--count', type=int, default=5)
    parser.add_argument('--align', action='store_true')
    parser.add_argument('--earlier-on-top', action='store_true')
    parser.add_argument('--empty', action='store_true')
    parser.add_argument('--no-shadows', action='store_true')
    parser.add_argument('--keep', default='1')
    args = parser.parse_args()
    for folder in sorted(p for p in args.source.iterdir() if p.is_dir()):
        outcome = compose(folder, args.result / folder.name, args.count, args.align, not args.earlier_on_top,
                          args.empty, not args.no_shadows, tuple(int(sid) for sid in args.keep.split(',')))
        found = len(outcome['report'].get('subjects', []))
        print(folder.name, outcome['status'], f'{found} 个主体', outcome.get('message', ''), ' '.join(outcome['warnings']))
