"""Expanded real context on all24 frozen public B frames, no output rescope."""
from pathlib import Path
import hashlib, json, resource, sys, time
Q = Path(__file__).resolve().parent; W = Q.parents[1]; PRIOR = Q.parent / 'v0614-stable-geometry'; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(Q), str(PRIOR), str(OLD), str(W)]
import cv2
import numpy as np
from PIL import Image
from imaging import read_rgb
from brush_mask import rasterize_frame
from verified_inputs import verify_scene
from native_context import observe_context
cv2.setNumThreads(1); clock = time.monotonic(); before = verify_scene('b', compiled=True)
dest = Q / 'native-observations'; dest.mkdir(exist_ok=False)
meta = json.loads((W / 'qa/v0607-cohort-continuity/cache/b/meta.json').read_text()); roi = meta['box']; x, y, r, b = roi
pixels = np.load(W / 'qa/v0607-cohort-continuity/cache/b/pixels.npy', mmap_mode='r')
visible = np.load(W / 'qa/v0611-evidence-contract/visibility-candidate/b/completed-background-visible.npy', mmap_mode='r')
eligible = np.load(W / 'qa/v0610-instance-ownership/whole-instance-candidate/b/eligible.npy', mmap_mode='r')
unknown = np.load(OLD / 'probe/b/unknown-shadow-proposals.npy', mmap_mode='r')
o = W / 'qa/v0608-region-cohorts/composed-pinned/b'; params = json.loads((o / 'request.json').read_text()); brush = params['remove_brush']
image_array = None; records = []
for i in range(24):
    begun = time.monotonic(); raw_path = Path(meta['sources'][i]['path'])
    assert hashlib.sha256(raw_path.read_bytes()).hexdigest() == meta['sources'][i]['sha256']
    rgb = read_rgb(raw_path, 4000); asset = params['ids'][i]
    masks = [o / 'library/brush-tracks' / brush['tracking']['id'] / (asset + '.mask.png'),
             W / 'qa/v0604-temporal-completion/reobserved/b' / f'{i:02d}.png',
             W / 'qa/v0611-evidence-contract/context-observation/b' / f'{i:02d}.png']
    exclusion = np.zeros(rgb.shape[:2], bool)
    for path in masks:
        a = np.array(Image.open(path)) > 0
        exclusion |= rasterize_frame(brush, asset, rgb.shape, base=a)
    shadow = np.zeros(rgb.shape[:2], bool); shadow[y:b, x:r] = unknown[i]
    matrix = meta['recipe']['transforms'][i]
    result = observe_context(rgb, exclusion, None if matrix is None else np.asarray(matrix), shadow,
                             np.asarray(visible[i]) & eligible[i] & ~unknown[i], roi)
    assert np.array_equal(result['pixels'][y:b, x:r], pixels[i]), 'Native expansion must reproduce original actual ROI RGB exactly'
    if image_array is None:
        image_array = np.lib.format.open_memmap(dest / 'rgb.npy', mode='w+', dtype=np.uint8, shape=(24, *rgb.shape))
    image_array[i] = result['rgb']
    obs = result['observation']
    np.savez(dest / f'{i:02d}.npz', **{k: v for k, v in obs.items() if isinstance(v, np.ndarray)})
    inside = (obs['points'][:, 0] >= x) & (obs['points'][:, 0] < r) & (obs['points'][:, 1] >= y) & (obs['points'][:, 1] < b)
    row = {'index': i, 'source_sha256': meta['sources'][i]['sha256'], 'detected': obs['detected'], 'retained': obs['retained'],
           'retained_inside_original_ROI': int(inside.sum()), 'retained_outside_original_ROI': int((~inside).sum()),
           'actual_original_ROI_float_RGB_bit_exact': True, 'seconds': time.monotonic() - begun}
    records.append(row); print(i, 'anchors', obs['retained'], 'inside', int(inside.sum()), 'outside', int((~inside).sum()), flush=True)
image_array.flush(); after = verify_scene('b', compiled=True); assert before == after
report = {'records': records, 'input_contract_before_after_equal': True, 'input_contract_fingerprint': before['fingerprint'],
          'original_ROI': roi, 'output_scope_and_global_geometries_unchanged': True,
          'outside_context_is_observed_candidate_not_clean_RGB_truth': True,
          'method_source_sha256': hashlib.sha256((Q / 'native_context.py').read_bytes()).hexdigest(),
          'seconds': time.monotonic() - clock, 'peak_MiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576}
(dest / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
print('done', report['seconds'], report['peak_MiB'], flush=True)
