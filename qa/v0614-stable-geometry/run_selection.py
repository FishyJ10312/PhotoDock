"""Replay all fixed source evidence into a new, non-overwriting directory."""
from pathlib import Path
import argparse, collections, copy, hashlib, itertools, json, resource, sys, time
Q = Path(__file__).resolve().parent; W = Q.parents[1]; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(Q), str(OLD), str(W)]
import cv2
import numpy as np
from stable_support import support_at
from geometry_selection import select_geometry, evidence_digest
from verified_inputs import verify_scene
cv2.setNumThreads(1)
parser = argparse.ArgumentParser(); parser.add_argument('--scene', choices=['a', 'b'], required=True)
parser.add_argument('--output', type=Path, required=True); parser.add_argument('--require-whole-correspondence', action='store_true')
args = parser.parse_args(); key = args.scene; dest = args.output.resolve()
assert dest.is_relative_to(Q) and not dest.exists(), 'New output directory under this QA required; never overwrite first results'
dest.mkdir(parents=True); clock = time.monotonic()
input_before = verify_scene(key)
(dest / 'input-contract-before.json').write_text(json.dumps(input_before, indent=2) + '\n')
frozen = json.loads((OLD / 'frozen-files.json').read_text())['files']
def checked(path):
    assert hashlib.sha256(path.read_bytes()).hexdigest() == frozen[str(path.relative_to(W))]['sha256']
    return path
origin = OLD / 'probe' / key
domain = np.load(checked(origin / 'domain.npy'))
halo = cv2.dilate(domain.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
yy, xx = np.where(halo); points = np.column_stack((xx, yy)).astype(np.float32)
reference = np.load(checked(origin / 'reference-anchors.npz'))['points']
support = np.full((24, *domain.shape), -1, np.int16); records = []; choices = collections.Counter()
for i in range(1, 24):
    record = json.loads(checked(origin / f'{i:02d}-fields.json').read_text())
    raw = np.load(checked(origin / f'{i:02d}-measurements.npz')); measured = {k: raw[k] for k in raw.files}
    digest = evidence_digest(measured, record['fields'], domain.shape)
    fields = select_geometry(measured, record['fields'], domain.shape, expected_digest=digest)
    potential = copy.deepcopy(record['fields'])
    for plane in potential.get('models', []):
        plane['accepted'] = True
    expected_support = support_at(potential, points, accepted_only=False)
    chosen_support = expected_support.copy()
    chosen_support[~np.isin(chosen_support, [j for j, plane in enumerate(fields.get('models', [])) if plane['accepted']])] = -1
    for j, plane in enumerate(fields.get('models', [])):
        choices[plane['selection']] += 1
        if plane['accepted']:
            assert np.array_equal(expected_support == j, chosen_support == j), 'Old/new potential support must not shift or shrink to easy points'
    support[i, yy, xx] = chosen_support
    out = dict(source_index=i, source_id=record['source_id'], raw_source_sha256=record['raw_source_sha256'],
               original_verified_evidence_digest=digest, fields=fields)
    (dest / f'{i:02d}-fields.json').write_text(json.dumps(out, indent=2) + '\n'); records.append(out)
np.save(dest / 'support.npy', support); np.save(dest / 'domain.npy', domain); np.save(dest / 'halo.npy', halo)
nodes = [(r['source_index'], j, set(p['discovery_reference_ids'])) for r in records
         for j, p in enumerate(r['fields'].get('models', [])) if p['accepted']]
groups = []; covered = np.zeros(domain.shape, bool)
for a, b, c in itertools.combinations(nodes, 3):
    if len({a[0], b[0], c[0]}) != 3:
        continue
    common = a[2] & b[2] & c[2]
    if len(common) < 6:
        continue
    xy = reference[sorted(common)]; eig = np.linalg.eigvalsh(np.cov(xy.T))
    if eig[0] < 1 or eig[0] / max(eig[1], 1e-12) < .04:
        continue
    region = domain & (support[a[0]] == a[1]) & (support[b[0]] == b[1]) & (support[c[0]] == c[1])
    if not region.any():
        continue
    covered |= region
    groups.append({'sources': [a[0], b[0], c[0]], 'planes': [a[1], b[1], c[1]],
                   'common_reference_anchor_ids': sorted(common), 'pixels': int(region.sum())})
np.save(dest / 'three-view-correspondence.npy', covered)
scope = json.loads(checked(origin / 'all-original-scope-coverage.json').read_text())
# Reconstruct exact immutable per-source scope shapes, not their bounding boxes.
from brush_mask import rasterize_frame
from imaging import warp_exclusion_mask
from PIL import Image
meta = json.loads((W / 'qa/v0607-cohort-continuity/cache' / key / 'meta.json').read_text()); ox, oy, rr, bb = meta['box']
params = json.loads((W / 'qa/v0608-region-cohorts/composed-pinned' / key / 'request.json').read_text())
alias = json.loads((W / 'qa/v0530-public-track' / key / 'manual-corrected-request.json').read_text())
assert params['ids'] == alias['ids']
for name in params['remove_brush']:
    if name != 'tracking':
        assert params['remove_brush'][name] == alias['remove_brush'][name], 'Frozen request alias changed manual selection intent'
full = []
for i in range(24):
    pair = []
    for base in [W / 'qa/v0604-temporal-completion/reobserved', W / 'qa/v0611-evidence-contract/context-observation']:
        a = np.array(Image.open(base / key / f'{i:02d}.png')) > 0
        a = rasterize_frame(params['remove_brush'], params['ids'][i], a.shape, base=a)
        matrix = meta['recipe']['transforms'][i]
        pair.append(warp_exclusion_mask(a, None if matrix is None else np.asarray(matrix), a.shape)[oy:bb, ox:rr])
    _, labels, stats, _ = cv2.connectedComponentsWithStats((pair[0] & pair[1]).astype(np.uint8), 8)
    for j in range(1, len(stats)):
        x, y, width, height, area = (int(v) for v in stats[j])
        if area < 1000:
            continue
        row = next(r for r in scope if r['source'] == i and r['world_box'] == [x + ox, y + oy, x + width + ox, y + height + oy] and r['pixels'] == area)
        mask = labels == j; count = int((covered & mask).sum())
        full.append({'source': i, 'world_box': row['world_box'], 'pixels': area,
                     'geometry_covered': count, 'entire_scope_geometry': count == area,
                     'actual_clean_colour_and_shadow_not_certified': True})
        np.save(dest / f'scope-{len(full) - 1:02d}.npy', mask)
assert len(full) == len(scope)
input_after = verify_scene(key)
assert input_before == input_after, 'Frozen inputs changed during same-scene geometry replay'
(dest / 'input-contract-after.json').write_text(json.dumps(input_after, indent=2) + '\n')
(dest / 'whole-scopes.json').write_text(json.dumps(full, indent=2) + '\n')
result = {'scene': key, 'choices': dict(choices), 'shared_groups': groups,
          'input_contract_before_after_equal': True, 'input_contract_fingerprint': input_before['fingerprint'],
          'geometry_covered_domain': int(covered.sum()), 'original_domain_pixels': int(domain.sum()),
          'all_original_scopes': len(full), 'entire_scopes_geometry': sum(r['entire_scope_geometry'] for r in full),
          'same_complete_spatial_holdout_and_potential_support': True,
          'foreground_classification_unchanged': True, 'actual_colour_or_final_removal_passed': False,
          'seconds': time.monotonic() - clock, 'peak_MiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576}
(dest / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps({k: v for k, v in result.items() if k != 'shared_groups'}, indent=2))
if args.require_whole_correspondence and not all(r['entire_scope_geometry'] for r in full):
    sys.exit(2)
