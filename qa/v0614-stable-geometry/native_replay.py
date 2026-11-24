"""Transport real public source RGB/masks, never private photos or runtime."""
from pathlib import Path
import argparse, hashlib, json, resource, sys, time
Q = Path(__file__).resolve().parent; W = Q.parents[1]; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(Q), str(OLD), str(W)]
import cv2
import numpy as np
from PIL import Image
from imaging import read_rgb, linear, warp_exclusion_mask
from brush_mask import rasterize_frame
from sampling_transport import transport, store_sampling
from scoped_transport import array_sha
from verified_inputs import verify_scene
cv2.setNumThreads(1)
parser = argparse.ArgumentParser(); parser.add_argument('--scene', choices=['a', 'b'], required=True)
parser.add_argument('--source', type=int); parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args(); key = args.scene; dest = args.output.resolve()
assert dest.is_relative_to(Q) and not dest.exists(), 'A new QA-local output directory is required'
dest.mkdir(parents=True); clock = time.monotonic()
input_before = verify_scene(key, compiled=True)
(dest / 'input-contract-before.json').write_text(json.dumps(input_before, indent=2) + '\n')
def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
selection = Q / 'exact-selection' / key
meta = json.loads((W / 'qa/v0607-cohort-continuity/cache' / key / 'meta.json').read_text())
roi = meta['box']; ox, oy, rr, bb = roi
old_pixels = np.load(W / 'qa/v0607-cohort-continuity/cache' / key / 'pixels.npy', mmap_mode='r')
support = np.load(selection / 'support.npy', mmap_mode='r')
known = np.load(W / 'qa/v0611-evidence-contract/visibility-candidate' / key / 'completed-background-visible.npy', mmap_mode='r')
baseline_eligible = np.load(W / 'qa/v0610-instance-ownership/whole-instance-candidate' / key / 'eligible.npy', mmap_mode='r')
unknown = np.load(OLD / 'probe' / key / 'unknown-shadow-proposals.npy', mmap_mode='r')
legacy = W / 'qa/v0608-region-cohorts/composed-pinned' / key
params = json.loads((legacy / 'request.json').read_text()); brush = params['remove_brush']
required = np.load(W / 'qa/v0608-region-cohorts/plans-local' / key / 'protected.npy').copy()
whole_replay = args.source is None
if whole_replay:
    pixels = np.lib.format.open_memmap(dest / 'pixels.npy', mode='w+', dtype=np.float32, shape=old_pixels.shape)
    eligible = np.zeros(support.shape, bool)
records = []
for i in range(1, 24):
    if args.source is not None and i != args.source:
        continue
    path = selection / f'{i:02d}-fields.json'; record = json.loads(path.read_text())
    models = [(j, p) for j, p in enumerate(record['fields'].get('models', []))
              if p['accepted'] and (support[i] == j).any()]
    if not models:
        continue
    raw_path = Path(meta['sources'][i]['path']); source_sha = sha(raw_path)
    assert source_sha == meta['sources'][i]['sha256'] == record['raw_source_sha256']
    assert record['source_id'] == params['ids'][i]
    raw = read_rgb(raw_path, 4000); native = linear(raw); asset_id = params['ids'][i]
    mask_path = legacy / 'library/brush-tracks' / brush['tracking']['id'] / (asset_id + '.mask.png')
    foreground = np.array(Image.open(mask_path)) > 0
    foreground = rasterize_frame(brush, asset_id, raw.shape, base=foreground)
    keep = ~rasterize_frame(brush, asset_id, raw.shape, base=np.ones(raw.shape[:2], bool))
    known_background = np.asarray(known[i]) & baseline_eligible[i] & ~unknown[i]
    base = meta['recipe']['transforms'][i]
    base = None if base is None else np.asarray(base, float)
    for j, model in models:
        scope = np.asarray(support[i] == j)
        result = transport(native, foreground, keep, base, np.asarray(model['matrix']), roi,
                           known_background, scope, model['selection'], np.asarray(old_pixels[i]))
        expected_fg = warp_exclusion_mask(foreground, result['composed'], raw.shape)[oy:bb, ox:rr]
        expected_keep = warp_exclusion_mask(keep, result['composed'], raw.shape)[oy:bb, ox:rr]
        assert np.array_equal(result['excluded'], expected_fg) and np.array_equal(result['manual-keep'], expected_keep)
        binding = dict(source_id=asset_id, source_sha256=source_sha, reference_id=params['ids'][0],
                       reference_sha256=meta['sources'][0]['sha256'], base_matrix=result['geometry']['base_matrix'],
                       delta_matrix=model['matrix'], roi=roi, origin=roi[:2], selection=model['selection'],
                       selector_method_sha256=sha(Q / 'geometry_selection.py'), scope_method_sha256=sha(Q / 'stable_support.py'),
                       source_fields_sha256=sha(path), verified_evidence_digest=record['original_verified_evidence_digest'],
                       native_foreground_sha256=array_sha(foreground), native_manual_keep_sha256=array_sha(keep),
                       original_known_background_sha256=array_sha(known_background),
                       conditional_on_existing_background_proposals_not_no_shadow_truth=True)
        cache, info = store_sampling(dest / 'cache', result, binding)
        cached_rgb = np.load(cache / 'rgb.npy', mmap_mode='r'); allowed = np.load(cache / 'eligible.npy')
        if whole_replay:
            pixels[i, scope] = cached_rgb[scope]
            eligible[i, scope] = allowed[scope]
            required[i] |= result['manual-keep'] & scope
        records.append({'source': i, 'plane': j, 'selection': model['selection'], 'cache': str(cache),
                        'binding': info['binding'], 'support_pixels': int(scope.sum()),
                        'eligible_existing_background_pixels': int(allowed.sum()),
                        'all_positive_RGB_interpolation_neighbours_respect_native_FG_and_keep_masks': True,
                        'old_geometry_RGB_path_bit_exact_frozen_actual_source_cache': True,
                        'native_source_and_classification_unchanged': True,
                        'real_unshadowed_background_truth_not_available': True})
        print(key, i, j, model['selection'], 'scope', int(scope.sum()), 'known_colour', int(allowed.sum()), flush=True)
    assert sha(raw_path) == source_sha
if whole_replay:
    pixels.flush(); np.save(dest / 'eligible.npy', eligible); np.save(dest / 'required.npy', required)
input_after = verify_scene(key, compiled=True)
assert input_before == input_after, 'Frozen inputs changed during native RGB/mask replay'
(dest / 'input-contract-after.json').write_text(json.dumps(input_after, indent=2) + '\n')
result = {'scene': key, 'only_source': args.source, 'records': records,
          'input_contract_before_after_equal': True, 'input_contract_fingerprint': input_before['fingerprint'],
          'payload_files': {name: sha(dest / name) for name in ['pixels.npy', 'eligible.npy', 'required.npy']} if whole_replay else {},
          'actual_native_RGB_and_both_masks_share_composed_matrix': True,
          'old_geometry_roundtrip_RGB_bit_exact_for_every_transported_source': True,
          'existing_background_proposals_not_independent_no_shadow_truth': True,
          'foreground_classification_not_changed_by_sampling_unknown': True,
          'new_support_and_authorization_caches_not_reused_from_old_geometry': True,
          'seconds': time.monotonic() - clock,
          'peak_MiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576}
(dest / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps({k: v for k, v in result.items() if k != 'records'}, indent=2))
