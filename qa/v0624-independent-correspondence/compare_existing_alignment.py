"""One unchanged B7 registration comparison; no GT or parameter search in fit."""
from pathlib import Path
import datetime, hashlib, json, resource, sys, time
import numpy as np
from PIL import Image, ImageDraw, ImageFont

Q = Path(__file__).resolve().parent
W = Q.parents[1]
sys.path.insert(0, str(W))
import cv2
from stacking import AlignmentReference
from camera_perspective import CameraPerspective
from imaging import align_to
from four_sample_evidence import gt_samples, errors

sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
def save(name, value):
    p = Q / name
    assert not p.exists(), name
    p.write_text(json.dumps(value, indent=2) + '\n')

frames = Q / 'public-data/spring-first-pair/frames'
save('existing-alignment-before-fit.json', {
    'utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'scope': 'unchanged B7 align_to per-source entry with CameraPerspective verify_every_frame=True, as used in masked long jobs with >=3 selected frames; no removal or synthesized RGB comparison',
    'source_files': {name: sha(W/name) for name in ['imaging.py','stacking.py','camera_perspective.py']},
    'same_fixed_images': {name: sha(frames/name) for name in ['0001.png','0002.png']},
    'no_GT_read_in_fit': True,
    'same_pixel_centres_and_full_native_grid': True,
    'no_hyperparameter_changes_or_second_attempt': True,
    'failure_policy': 'retain actual failure, no identity substitution or relaxed gate',
    'prior_RAFT_and_zero_flow_results_remain_unchanged': True,
})
ref = np.asarray(Image.open(frames/'0001.png').convert('RGB'))
src = np.asarray(Image.open(frames/'0002.png').convert('RGB'))
cache = AlignmentReference(ref)
diagnostics = {}
started = time.perf_counter()
try:
    warped, valid, matrix = align_to(ref, src, reference_cache=cache,
        camera_perspective=CameraPerspective(cache, verify_every_frame=True), diagnostics=diagnostics)
except (ValueError, cv2.error) as exc:
    save('existing-alignment-first-failure.json', {
        'error_type': type(exc).__name__, 'message': str(exc),
        'seconds': time.perf_counter()-started, 'parameters_changed': False,
        'not_scored_as_identity': True,
    })
    print('B7 existing alignment rejected; first failure retained, no fabricated baseline.')
    sys.exit(0)
del warped, valid
matrix = np.asarray(matrix, dtype=np.float64)
if matrix.shape == (2,3):
    matrix = np.vstack([matrix, [0,0,1]])
forward_matrix = np.linalg.inv(matrix)
h,w = ref.shape[:2]
yy,xx = np.mgrid[:h,:w]
points = np.stack([xx,yy],axis=-1).astype(np.float64)
pred = (cv2.perspectiveTransform(points.reshape(1,-1,2), forward_matrix).reshape(h,w,2)-points).astype(np.float32)
p = Q/'existing-alignment-forward.npz'
assert not p.exists()
np.savez_compressed(p, flow=pred)
save('existing-alignment-frozen-before-GT.json', {
    'SHA256': sha(p), 'source_to_reference_matrix': matrix.tolist(),
    'reference_to_source_matrix': forward_matrix.tolist(), 'diagnostics': diagnostics,
    'seconds': time.perf_counter()-started,
    'peak_RSS_MiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024**2,
    'all_native_points_retained': True,
    'prediction_saved_before_this_baseline_GT_score': True,
})

# Secondary scoring begins only after the unchanged baseline is frozen.
sys.path.insert(0,str(Q/'decoder-libs'))
import h5py
with h5py.File(Q/'public-data/spring-first-pair/evaluation-only/forward.flo5','r') as f:
    samples = gt_samples(f['flow'][:], (h,w))
e = errors(pred, samples)
def stats(x, mask):
    a = x[mask & np.isfinite(x)]
    return {'pixels': int(len(a)), 'mean': float(a.mean()), 'median': float(np.median(a)),
        'p95': float(np.quantile(a,.95)), 'p99': float(np.quantile(a,.99)),
        'max': float(a.max()), 'fraction_le_0_5': float((a<=.5).mean())}
new = json.loads((Q/'spring-first-evaluation.json').read_text())
result = {'scope': 'rendered first-pair native geometry, existing B7 alignment versus isolated RAFT; not real photographs or removal',
    'existing_B7_min4': stats(e['min_error'], e['valid']),
    'existing_B7_all4_max': stats(e['max_error'],e['valid']),
    'RAFT_min4': new['official_style_min4'], 'no_training_or_runtime_update': True}
save('existing-versus-dense-first.json',result)
nf = np.load(Q/'spring-first-error-fields.npz')
def heat(x):
    t = np.clip(x/5,0,1)
    c = np.stack([np.minimum(t*2,1),np.maximum(1-np.abs(t-.5)*2,0),np.maximum(1-t*2,0)],-1)
    c[~e['valid']] = .25
    return Image.fromarray((c*255).astype(np.uint8))
box = tuple(json.loads((Q/'dense-flow-first/protocol-before-predictions.json').read_text())['comparison_crop'])
page = Image.new('RGB',(1536,710),(25,27,30));draw=ImageDraw.Draw(page)
font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',12)
for j,(im,label) in enumerate([(Image.fromarray(ref),'Spring rendered source / NOT a photograph'),
    (heat(e['min_error']),'Existing B7 alignment EPE / 0 blue -> >=5 red'),
    (heat(nf['min_error']),'New isolated dense flow EPE / same scale')]):
    whole=im.copy();whole.thumbnail((512,288));page.paste(whole,(j*512,25))
    page.paste(im.crop(box),(j*512,350));draw.text((j*512+5,5),label,font=font,fill='white')
draw.text((5,321),f'Same fixed native100%crop {box}; independent four-phase GT; NOT cleaned-photo before/after',font=font,fill='white')
draw.text((5,680),f'Existing mean EPE {result["existing_B7_min4"]["mean"]:.4f}px; dense {result["RAFT_min4"]["mean"]:.4f}px; false confidence retained',font=font,fill='white')
page.save(Q/'existing-versus-dense-comparison.png')
print(json.dumps(result,indent=2))
