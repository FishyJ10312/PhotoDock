"""First peopleInShade conditional RGB test. No evaluation-only image reads."""
from pathlib import Path
import hashlib, itertools, json, resource, sys, time
Q = Path(__file__).resolve().parent; sys.path[:0] = [str(Q)]
import cv2
import numpy as np
from PIL import Image
from shared_surfaces import observe, measurements, fit_fields, support_at, warp_source, colour_mean
from conditional_sampler import joint_gate, codes
from scoped_transport import store_transport
cv2.setNumThreads(1)
protocol = json.loads((Q / 'independent-protocol-before-images.json').read_text())
assert hashlib.sha256((Q / 'shared_surfaces.py').read_bytes()).hexdigest() == protocol['method_source_sha256']
driver_freeze = Q / 'independent-public-driver-freeze.json'
assert not driver_freeze.exists()
driver_freeze.write_text(json.dumps({'frozen_before_input_image_reads': True,
    'core_sha256': protocol['method_source_sha256'],
    'files': {name: hashlib.sha256((Q / name).read_bytes()).hexdigest() for name in
              ['run_independent_public.py', 'conditional_sampler.py', 'scoped_transport.py']},
    'whole_domain_requires_three_geometry_and_three_clean_RGB_views': True,
    'all_original_internal_external_edges_gate_codes': 2,
    'no_evaluation_only_reference_images_used_by_predictor': True}, indent=2) + '\n')
root = Q / 'public-independent'; dest = Q / 'public-first-result'; dest.mkdir(exist_ok=False)
manifest = json.loads((root / 'manifest.json').read_text()); clock = time.monotonic()
expected = {str((Q / r['path']).resolve()): r['sha256'] for r in manifest['records']}

def load(path):
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected[str(path.resolve())]
    return np.array(Image.open(path))

rgb = np.stack([load(root / 'inputs/input' / f'{i:02d}.jpg') for i in range(24)])
labels = np.stack([load(root / 'inputs/groundtruth' / f'{i:02d}.png') for i in range(24)])
linear = lambda a: np.where(a <= .04045, a / 12.92, ((a + .055) / 1.055) ** 2.4).astype(np.float32)
raw = linear(rgb.astype(np.float32) / 255)
visible = labels == 0
domain = np.isin(labels, [50, 170, 255]).any(0) & ~(labels == 85).any(0)
halo = cv2.dilate(domain.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
yy, xx = np.where(halo); points = np.column_stack((xx, yy)).astype(np.float32)
shape = domain.shape
baseline = raw.mean(0, dtype=np.float32)
support = np.full((24, *shape), -1, np.int16)
pixels = np.zeros_like(raw); clean = np.zeros(labels.shape, bool)
ref = observe(rgb[0], visible[0], ~visible[0]); records = []
for i in range(1, 24):
    source = observe(rgb[i], visible[i], ~visible[i]); measured, matches = measurements(ref, source)
    fields = fit_fields(measured, shape)
    if fields['accepted']:
        support[i, yy, xx] = support_at(fields, points)
    np.savez(dest / f'{i:02d}-measurements.npz', **measured)
    record = {'source': i, 'frame': manifest['inputs'][i], 'matches': matches,
              'anchors': source['retained'], 'fields': fields, 'scope_pixels': int((support[i] >= 0).sum())}
    for j, plane in enumerate(fields.get('models', [])):
        if not plane['accepted'] or not np.any(support[i] == j):
            continue
        transformed, excluded, keep, valid, matrix = warp_source(raw[i], ~visible[i], np.zeros(shape, bool),
                                                                 np.eye(3), plane['matrix'], shape)
        scope = support[i] == j
        binding = dict(source_id=str(manifest['inputs'][i]),
                       source_sha256=expected[str((root / 'inputs/input' / f'{i:02d}.jpg').resolve())],
                       reference_id=str(manifest['inputs'][0]), base_matrix=np.eye(3).tolist(),
                       delta_matrix=plane['matrix'], origin=[0, 0], geometry_method_sha256=protocol['method_source_sha256'])
        cache, contract = store_transport(dest / 'native-transport-scoped', transformed, excluded, keep, valid, scope, binding)
        scoped = np.load(cache / 'valid.npy')
        pixels[i, scope] = transformed[scope]
        clean[i, scope] = (scoped & ~excluded & ~keep)[scope]
        plane['native_transport_binding'] = contract['binding']
    (dest / f'{i:02d}-fields.json').write_text(json.dumps(record, indent=2) + '\n'); records.append(record)
    print(i, 'anchors', source['retained'], 'measured', matches['measured'], 'planes',
          sum(x['accepted'] for x in fields.get('models', [])), 'scope', record['scope_pixels'], flush=True)
nodes = [(r['source'], j, set(p['discovery_reference_ids'])) for r in records
         for j, p in enumerate(r['fields'].get('models', [])) if p['accepted']]
geometry = np.zeros(shape, bool); donors = np.zeros_like(clean); groups = []
for a, b, c in itertools.combinations(nodes, 3):
    if len({a[0], b[0], c[0]}) < 3:
        continue
    common = a[2] & b[2] & c[2]
    if len(common) < 6:
        continue
    anchors = ref['points'][sorted(common)]; eig = np.linalg.eigvalsh(np.cov(anchors.T))
    if eig[0] < 1 or eig[0] / max(eig[1], 1e-12) < .04:
        continue
    region = halo & (support[a[0]] == a[1]) & (support[b[0]] == b[1]) & (support[c[0]] == c[1])
    if not region.any():
        continue
    geometry |= region
    rgb_region = region & clean[a[0]] & clean[b[0]] & clean[c[0]]
    for index in [a[0], b[0], c[0]]:
        donors[index] |= rgb_region
    groups.append({'sources': [a[0], b[0], c[0]], 'planes': [a[1], b[1], c[1]],
                   'common_discovery_reference_anchors': sorted(common),
                   'geometry_pixels': int((region & domain).sum()),
                   'actual_RGB_pixels': int((rgb_region & domain).sum())})
result = colour_mean(pixels, donors, domain, baseline)
gate = joint_gate(pixels, donors, domain, result['output']) if result['accepted'] else None
accepted = bool(result['accepted'] and gate['accepted'])
output = result['output'] if accepted else baseline.copy()
def save(name, data):
    Image.fromarray(np.clip(np.rint(codes(data)), 0, 255).astype(np.uint8)).save(dest / name)
save('before.png', baseline); save('output.png', output)
if result['accepted']:
    save('proposed-not-adopted.png' if not accepted else 'accepted-candidate.png', result['output'])
for name, a in [('domain', domain), ('geometry-covered', geometry), ('support', support),
                ('eligible', donors), ('actual-colour', pixels), ('output-linear', output)]:
    np.save(dest / (name + '.npy'), a)
count = donors.sum(0, dtype=np.int16)
summary = {'scene': 'CDNet peopleInShade', 'native_shape': list(shape), 'frames': manifest['inputs'],
    'first_conditional_test_after_frozen_method_and_driver': True,
    'accepted': accepted, 'reason': gate['reason'] if gate else result['reason'],
    'conditional_on_supplied_official_visibility_not_detector_test': True,
    'labels_50_170_255_excluded_from_all_anchor_and_RGB_donor_footprints': True,
    'domain_pixels': int(domain.sum()), 'geometry_covered_domain': int((geometry & domain).sum()),
    'colour_covered_domain': int(((count >= 3) & domain).sum()),
    'minimum_colour_sources': int(count[domain].min()), 'groups': groups, 'joint_gate': gate,
    'output_equals_baseline': bool(np.array_equal(output, baseline)),
    'outside_requested_domain_bit_exact': bool(np.array_equal(output[~domain], baseline[~domain])),
    'complete_person_or_shadow_detection_accuracy_not_tested': True,
    'first_result_frozen_before_reference_evaluation': True,
    'seconds': time.monotonic() - clock, 'peak_MiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576,
    'output_sha256': hashlib.sha256((dest / 'output.png').read_bytes()).hexdigest()}
(dest / 'frozen-result.json').write_text(json.dumps(summary, indent=2) + '\n')
print(json.dumps({k: v for k, v in summary.items() if k != 'groups'}, indent=2), flush=True)
