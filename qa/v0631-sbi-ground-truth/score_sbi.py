"""QA0631: score SBI clean-background outputs against the dataset's ground-truth backgrounds.

usage: python score_sbi.py <sbi_dir> <runs.json> <out_dir>

<sbi_dir>/seq/<Name>/*.png   sequence frames (the zips contain only the dataset's "used frames")
<sbi_dir>/seq/GT/GT_<Name>.png
runs.json                    written by the Composer run (frames used + output path per variant)

Metrics, all at native resolution in 8-bit sRGB codes:
  mae          mean |out - GT| over pixels and channels
  within2/10   % pixels whose worst channel differs by <= 2 / <= 10 codes
  worst_region largest 8-connected region with worst-channel error > 20 codes (likely residual person),
               its area in pixels, % of frame and bounding box
Baselines: plain per-pixel temporal median of the same frames, and the main (first) frame unprocessed.
Read-only on inputs; writes scores.json, scores.md and one panel PNG per sequence (the QA copy converted them to JPEG q90 with sips).
"""
import json, sys
from pathlib import Path
import numpy as np
import cv2

REGION_CODES = 20


def load(p):
    a = cv2.imread(str(p), cv2.IMREAD_COLOR)
    if a is None:
        raise ValueError('cannot read %s' % p)
    return a[..., ::-1].astype(np.int16)


def score(out, gt):
    d = np.abs(out - gt)
    worst = d.max(-1)
    n, lab, stats, _ = cv2.connectedComponentsWithStats((worst > REGION_CODES).astype(np.uint8), connectivity=8)
    region = None
    if n > 1:
        k = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        x, y, w, h, area = (int(v) for v in stats[k])
        region = {'area_px': area, 'area_pct': round(100 * area / worst.size, 3), 'bbox_xywh': [x, y, w, h]}
    return {'mae': round(float(d.mean()), 3), 'within2': round(float((worst <= 2).mean() * 100), 2),
            'within10': round(float((worst <= 10).mean() * 100), 2), 'worst_region': region}, worst


def heat(worst):
    v = np.clip(worst * (255 / 60), 0, 255).astype(np.uint8)
    return cv2.applyColorMap(v, cv2.COLORMAP_INFERNO)[..., ::-1]


def main():
    sbi, runs, out = Path(sys.argv[1]), json.load(open(sys.argv[2])), Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    by = {}
    for r in runs:
        by.setdefault(r['seq'], {})[r['variant']] = r
    table = {}
    for seq, variants in by.items():
        gt = load(sbi / 'seq' / 'GT' / ('GT_%s.png' % seq))
        frames = [load(sbi / 'seq' / seq / f) for f in next(iter(variants.values()))['frames']]
        cand = {'main_frame': frames[0], 'temporal_median': np.median(np.stack(frames), 0).round().astype(np.int16)}
        for v, r in variants.items():
            if r.get('status') == 'done':
                cand['composer_' + v] = load(r['output'])
        res, worsts = {}, {}
        for k, img in cand.items():
            if img.shape != gt.shape:
                res[k] = {'error': 'shape %s vs GT %s' % (img.shape, gt.shape)}
                continue
            res[k], worsts[k] = score(img, gt)
        table[seq] = {'frames_used': len(frames), 'size': [gt.shape[1], gt.shape[0]], 'scores': res}
        # panel: main | composer clean | composer clean+people | median | GT ; heatmaps below
        keys = [k for k in ('main_frame', 'composer_clean', 'composer_clean_people', 'temporal_median') if k in worsts]
        top = np.concatenate([cand[k] for k in keys] + [gt], 1).clip(0, 255).astype(np.uint8)
        bot = np.concatenate([heat(worsts[k]) for k in keys] + [np.zeros_like(gt, np.uint8)], 1)
        panel = np.concatenate([top, bot], 0)
        scale = max(1, int(round(600 / gt.shape[0]))) if gt.shape[0] < 300 else 1
        if scale > 1:
            panel = cv2.resize(panel, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
        cv2.imwrite(str(out / ('%s_panel.png' % seq)), panel[..., ::-1])
    json.dump(table, open(out / 'scores.json', 'w'), indent=1)
    lines = ['| 序列 | 尺寸 | 帧 | 方法 | MAE | ≤2 码 % | ≤10 码 % | 最大残留区（>20 码）px / % |', '|---|---|---|---|---|---|---|---|']
    for seq, t in table.items():
        for k, s in t['scores'].items():
            if 'error' in s:
                lines.append('| %s | %dx%d | %d | %s | %s |  |  |  |' % (seq, *t['size'], t['frames_used'], k, s['error'])); continue
            reg = s['worst_region']
            lines.append('| %s | %dx%d | %d | %s | %.2f | %.1f | %.1f | %s |' % (seq, *t['size'], t['frames_used'], k, s['mae'], s['within2'], s['within10'],
                         '%d / %.2f' % (reg['area_px'], reg['area_pct']) if reg else '0'))
    (out / 'scores.md').write_text('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
