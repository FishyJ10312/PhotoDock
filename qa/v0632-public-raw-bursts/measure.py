"""Noise reduction and detail retention of merged outputs against the main (first) frame,
plus 100% crops (main | continuous | clean | clean with person model) for visual review.
No ground truth: this measures merge quality, not passer-by removal.
Usage: measure.py ROOT RUN_JSON OUT_DIR  (ROOT as given to run_composer.py; 16-bit TIFF frames)"""
import sys, json
from pathlib import Path
import cv2, numpy as np
root, run, out = Path(sys.argv[1]), json.load(open(sys.argv[2])), Path(sys.argv[3]); out.mkdir(exist_ok=True)
def lin(path, size=None):
    im = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)[..., ::-1].astype(np.float32)
    im /= 65535. if im.max() > 255 else 255.
    if size and (im.shape[1], im.shape[0]) != tuple(size): im = cv2.resize(im, tuple(size), interpolation=cv2.INTER_AREA)
    return np.where(im <= .04045, im / 12.92, ((im + .055) / 1.055) ** 2.4)
def Y(im): return im @ np.array([.2126, .7152, .0722], np.float32)
def g(x, s): return cv2.GaussianBlur(x, (0, 0), s)
def localstd(x, s=6): m = g(x, s); return np.sqrt(np.maximum(g(x * x, s) - m * m, 0))
def mad(v): return float(1.4826 * np.median(np.abs(v - np.median(v))))
def srgb8(l, gain): l = np.clip(l * gain, 0, 1); return (np.where(l <= .0031308, l * 12.92, 1.055 * l ** (1 / 2.4) - .055) * 255 + .5).astype(np.uint8)
report = {}
for name, cases in run.items():
    frames = sorted(p for p in (root / name).iterdir() if p.suffix.lower() in ('.tif', '.tiff')); n = len(frames)
    if not frames: continue
    ref = lin(frames[0]); yr = Y(ref); size = (ref.shape[1], ref.shape[0])
    rep = {'frames': n, 'ideal_noise_factor': round(n ** .5, 2)}
    # static vs moving: compare every frame (unaligned is fine for a mask only when camera barely moves; use merged instead)
    labels = [k for k in cases if k != 'inputs_unchanged']
    suffix = '' if 'smooth_tiff16_match' in cases else '_noalign'
    for label in labels:
        c = cases.get(label, {})
        if c.get('status') != 'done': rep[label] = c.get('status'); continue
        m = lin(c['output'], size); ym = Y(m)
        diff = np.abs(g(ym, 3) - g(yr, 3)) / (g(yr, 3) + .01)
        static = diff < .06
        mid = (g(yr, 3) > .01) & (g(yr, 3) < .7)
        ls = localstd(g(yr, 2))
        flat = static & mid & (ls < np.percentile(ls[mid], 30))
        tex = static & mid & (ls > np.percentile(ls[mid], 85))
        hp_r, hp_m = yr - g(yr, 2), ym - g(ym, 2)
        bp_r, bp_m = g(yr, 1.5) - g(yr, 4), g(ym, 1.5) - g(ym, 4)
        nr = mad(hp_r[flat]) / max(mad(hp_m[flat]), 1e-9)
        det = float(np.sqrt(np.mean(bp_m[tex] ** 2) / np.mean(bp_r[tex] ** 2)))
        # remove the noise share of band-pass energy (measured on flat areas) before comparing detail
        nr2, nm2 = np.mean(bp_r[flat] ** 2), np.mean(bp_m[flat] ** 2)
        det_c = float(np.sqrt(max(np.mean(bp_m[tex] ** 2) - nm2, 1e-12) / max(np.mean(bp_r[tex] ** 2) - nr2, 1e-12)))
        rep[label] = {'noise_factor': round(nr, 2), 'detail_ratio': round(det, 3), 'detail_ratio_noise_corrected': round(det_c, 3), 'moving_pct': round(float((~static & mid).mean() * 100), 1),
                      'flat_px': int(flat.sum()), 'texture_px': int(tex.sum())}
        if label == 'smooth_tiff16_match' + suffix:
            # crops: most textured static block and most changed block, 100% (512 px)
            B = 512; H, W = yr.shape
            score_t = cv2.resize((tex).astype(np.float32), (W // B, H // B), interpolation=cv2.INTER_AREA)
            score_m = cv2.resize((~static & mid).astype(np.float32), (W // B, H // B), interpolation=cv2.INTER_AREA)
            gain = float(min(4, .18 / max(np.median(yr[mid]), 1e-3)))
            panels = {}
            for kind, sc in (('detail', score_t), ('motion', score_m)):
                by, bx = np.unravel_index(np.argmax(sc), sc.shape); y0, x0 = by * B, bx * B
                row = [srgb8(ref[y0:y0+B, x0:x0+B], gain)]
                for other in ('smooth_tiff16_match' + suffix, 'clean_jpg' + suffix, 'clean_people_jpg' + suffix):
                    oc = cases.get(other, {})
                    if oc.get('status') == 'done': row.append(srgb8(lin(oc['output'], size)[y0:y0+B, x0:x0+B], gain))
                strip = np.hstack([np.pad(p, ((0, 0), (0, 6), (0, 0))) for p in row])
                cv2.imwrite(str(out / f'{name}_{kind}.jpg'), strip[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 88])
                panels[kind] = [int(x0), int(y0)]
            rep['crops'] = panels; rep['display_gain'] = round(gain, 2)
    report[name] = rep; print(name, json.dumps(rep), flush=True)
(out / 'metrics.json').write_text(json.dumps(report, indent=1))
