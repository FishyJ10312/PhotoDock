"""Score result bundles against the acceptance bars of the time-composite plan.

Usage: evaluate.py SRC RESULT REPORT.json [--again RESULT2]
SRC and RESULT hold one folder per sequence (formats in README.md). --again
names a second run of the same engine on the same input, for the byte-for-byte
determinism check. Prints a Markdown summary; exit status 1 when a gate fails.
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bundle
import seqmetrics as m

# metric -> (share of evaluated sequences that must pass, what one sequence must show)
GATES = {
    'failure_visible': (1., '状态和提示与预期一致'),
    'identification': (.9, '主运动员是一个独立主体，且是默认预选'),
    'tracking': (.9, '保留的主体没有串到别的人或物上'),
    'recall': (1., f'每个标注瞬间的遮罩召回 ≥ {m.RECALL_MIN:.0%}'),
    'residual': (1., f'主体以外与参考差异 ≤ {m.RESIDUAL_CODES:g} 码值的像素 ≥ {m.RESIDUAL_MIN:.1%}'),
    'seam': (1., f'每个瞬间的接缝 ≤ {m.SEAM_LIMIT:g} 码值'),
    'spacing': (1., f'相邻瞬间间距的变异系数 ≤ {m.SPACING_CV_MAX}'),
    'deterministic': (1., '两次运行输出逐字节一致'),
    'usable': (.8, '人工评分：选好主体后不需要再修正'),
}


def warp(image, matrix, size, interpolation):
    if matrix is None:
        return bundle.fit(image, size, interpolation)
    # Labels and frames are stored at source size; the transform is stated at output size.
    image = bundle.fit(image, size, interpolation)
    return cv2.warpAffine(image, matrix, (size[1], size[0]), flags=interpolation,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=m.IGNORE if image.ndim == 2 else 0)


def score(source, result_dir, again=None):
    labels = bundle.load_labels(source)
    expect = labels['expect'] if labels else {'status': 'done', 'warnings': []}
    try:
        result = bundle.load_result(result_dir)
    except bundle.BundleError as error:
        return {'error': str(error), 'pass': {'failure_visible': False}}
    row = {'status': result['status'], 'warnings': result['warnings'], 'seconds': result['seconds'], 'pass': {}}
    row['pass']['failure_visible'] = (
        expect['status'] in ('any', result['status']) and set(expect['warnings']) <= set(result['warnings'])
        and (result['status'] == 'done' or bool(result['message'].strip())))
    review = Path(result_dir) / 'review.json'
    if review.is_file():
        row['pass']['usable'] = json.loads(review.read_text(encoding='utf-8')).get('usable') is True
    if result['status'] != 'done':
        row['message'] = result['message']
        return row

    output = bundle.read_rgb(result['output'])
    size = output.shape[:2]
    base = bundle.read_rgb(result['base'], size)
    frames = {p.name: p for p in bundle.frame_paths(source)}
    order = result['frames']
    masks = {s['id']: {f: bundle.read_map(p, size) > 127 for f, p in s['masks'].items()} for s in result['subjects']}
    kept = [s['id'] for s in result['subjects'] if s['kept']]
    default = next((s['id'] for s in result['subjects'] if s['default']), None)
    instances = [(i['subject'], i['frame']) for i in result['instances']]
    row.update(subjects=len(masks), kept=kept, instances=len(instances), output_size=[size[1], size[0]])

    if again is not None:
        try:
            second = bundle.load_result(again)
            row['pass']['deterministic'] = (second['status'] == 'done'
                                            and bundle.sha256(result['output']) == bundle.sha256(second['output']))
        except bundle.BundleError:
            row['pass']['deterministic'] = False

    instance_masks = [masks[s][f] for s, f in instances]
    clean = labels['clean'] if labels and labels['clean'] else None
    reference = bundle.read_rgb(clean, size) if clean else base
    share = m.residual(output, reference, instance_masks, m.noise_sigma(size) if clean else 0.)
    row['residual'] = {'clean_share': share, 'reference': 'empty_scene' if clean else 'bundle_base'}
    if share is not None:
        row['pass']['residual'] = share >= m.RESIDUAL_MIN

    seams = []
    for sid, frame in instances:
        name = order[frame] if frame < len(order) else None
        if name not in frames:
            continue
        pasted = warp(bundle.read_rgb(frames[name]), result['transforms'].get(frame), size, cv2.INTER_AREA)
        others = np.zeros(size, bool)
        for other, by_frame in masks.items():
            if other != sid and frame in by_frame:
                others |= by_frame[frame]
        value = m.seam(pasted, base, masks[sid][frame], others)
        if value is not None:
            seams.append(round(value, 3))
    if seams:
        row['seam'] = {'worst': max(seams), 'per_instance': seams}
        row['pass']['seam'] = max(seams) <= m.SEAM_LIMIT

    cvs, overlaps = [], []
    for sid in kept:
        chosen = [masks[sid][f] for s, f in sorted(instances, key=lambda item: item[1]) if s == sid]
        cv = m.spacing_cv([c for c in map(m.centroid, chosen) if c])
        if cv is not None:
            cvs.append(round(cv, 4))
        overlap = m.adjacent_overlap(chosen)
        if overlap is not None:
            overlaps.append(round(overlap, 4))
    if cvs:
        row['spacing_cv'] = max(cvs)
        row['pass']['spacing'] = max(cvs) <= m.SPACING_CV_MAX
    if overlaps:
        row['adjacent_overlap'] = max(overlaps)

    if labels and labels['frames'] and labels['expect']['status'] != 'refused':
        main, found, clean_frames, switches, recalls = labels['main'], [], 0, 0, []
        for name, path in labels['frames'].items():
            if name not in order:
                continue
            frame = order.index(name)
            label = warp(bundle.read_map(path), result['transforms'].get(frame), size, cv2.INTER_NEAREST)
            if not (label == main).any():
                continue
            here = {sid: by_frame[frame] for sid, by_frame in masks.items() if frame in by_frame}
            best, _, merged = m.identify(label, main, here)
            found.append(best)
            clean_frames += best is not None and not merged
            for sid in kept:
                if sid in here:
                    switches += m.switched(label, main, here[sid])
            if best is not None:
                recall, precision = m.recall_precision(here[best], label, main)
                recalls.append({'frame': name, 'recall': round(recall, 4), 'precision': round(precision, 4)})
        if found:
            same = len(set(found)) == 1 and found[0] is not None
            row['identification'] = {'labelled_frames': len(found), 'subject': found[0] if same else None,
                                     'unmerged_frames': clean_frames, 'default': default}
            row['pass']['identification'] = same and clean_frames == len(found) and found[0] == default
            row['tracking'] = {'switches': switches}
            row['pass']['tracking'] = switches == 0 and same
            if recalls:
                row['recall'] = {'worst': min(r['recall'] for r in recalls), 'frames': recalls}
                row['pass']['recall'] = row['recall']['worst'] >= m.RECALL_MIN
    return row


def summarise(rows):
    summary = {}
    for metric, (needed, meaning) in GATES.items():
        verdicts = [row['pass'][metric] for row in rows.values() if metric in row['pass']]
        if verdicts:
            share = sum(verdicts) / len(verdicts)
            summary[metric] = {'evaluated': len(verdicts), 'passed': sum(verdicts), 'share': round(share, 4),
                               'needed': needed, 'gate_passed': share >= needed, 'meaning': meaning}
    return summary


def markdown(rows, summary):
    lines = ['| 指标 | 通过 / 已测 | 门槛 | 结论 |', '| --- | --- | --- | --- |']
    for metric, s in summary.items():
        lines.append(f"| {metric}：{s['meaning']} | {s['passed']} / {s['evaluated']} | ≥ {s['needed']:.0%} 的序列 | "
                     f"{'达标' if s['gate_passed'] else '未达标'} |")
    lines += ['', '| 序列 | 状态 | ' + ' | '.join(GATES) + ' |', '| --- | --- |' + ' --- |' * len(GATES)]
    for name, row in rows.items():
        cells = ['—' if k not in row['pass'] else '✓' if row['pass'][k] else '✗' for k in GATES]
        lines.append(f"| {name} | {row.get('status', '无法读取')} | " + ' | '.join(cells) + ' |')
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('source', type=Path)
    parser.add_argument('result', type=Path)
    parser.add_argument('report', type=Path)
    parser.add_argument('--again', type=Path)
    args = parser.parse_args(argv)
    rows = {}
    for folder in sorted(p for p in args.source.iterdir() if p.is_dir()):
        rows[folder.name] = score(folder, args.result / folder.name, args.again / folder.name if args.again else None)
    summary = summarise(rows)
    args.report.write_text(json.dumps({'summary': summary, 'sequences': rows}, ensure_ascii=False, indent=1),
                           encoding='utf-8')
    print(markdown(rows, summary))
    return 0 if summary and all(s['gate_passed'] for s in summary.values()) else 1


if __name__ == '__main__':
    sys.exit(main())
