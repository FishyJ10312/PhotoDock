"""Develop public RAW bursts (DNG, CR2, NEF, RAF, ...) to 16-bit sRGB TIFF outside PhotoDock.
Fixed, frame-independent settings: frame 1 camera white balance and one gain for the whole burst;
no lens-shading correction, no denoise, no auto-brightness. Each sub-folder of SRC is one burst.
Usage: convert_raw.py SRC OUT  (originals are only read)"""
import sys, json, hashlib
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(REPO))
import numpy as np, rawpy
import hidepth
from PIL import ImageCms
RAW = ('.dng', '.cr2', '.cr3', '.nef', '.raf', '.orf', '.rw2', '.pef', '.arw')
SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
src, dst = Path(sys.argv[1]), Path(sys.argv[2]); dst.mkdir(parents=True, exist_ok=True)
log = {}
for burst in sorted(p for p in src.iterdir() if p.is_dir()):
    frames = sorted(p for p in burst.iterdir() if p.suffix.lower() in RAW)
    if len(frames) < 2: continue
    with rawpy.imread(str(frames[0])) as r: wb = list(r.camera_whitebalance)
    gain = None; out = dst / burst.name; out.mkdir(exist_ok=True); rec = []
    for f in frames:
        with rawpy.imread(str(f)) as r:
            lin = r.postprocess(user_wb=wb, no_auto_bright=True, output_bps=16, gamma=(1, 1),
                                output_color=rawpy.ColorSpace.sRGB, use_camera_wb=False, user_flip=None).astype(np.float32) / 65535
        if gain is None:
            y = lin @ np.array([.2126, .7152, .0722], np.float32)
            gain = float(min(16., .80 / max(np.percentile(y, 99.5), 1e-4)))
        lin = np.clip(lin * gain, 0, 1)
        p = out / (f.stem + '.tif')
        with open(p, 'wb') as fh: hidepth.write_tiff16(fh, hidepth.encode16(lin), SRGB, software='qa0632 convert_raw')
        rec.append({'dng': f.name, 'dng_sha256': hashlib.sha256(f.read_bytes()).hexdigest(), 'tif': p.name,
                    'clipped_pct': round(float((lin >= 1).any(2).mean() * 100), 3)})
    log[burst.name] = {'wb': wb, 'gain': round(gain, 3), 'frames': rec, 'size': list(lin.shape[1::-1])}
    print(burst.name, len(frames), 'gain', round(gain, 2), 'size', lin.shape[1], lin.shape[0], flush=True)
(dst / 'convert.json').write_text(json.dumps(log, indent=1))
