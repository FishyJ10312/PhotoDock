"""Unopened controlled images after method freeze; no empty input frame."""
from pathlib import Path
import hashlib, json, resource, sys, time
Q = Path(__file__).resolve().parent; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(Q), str(OLD)]
import cv2
import numpy as np
from PIL import Image
from image_control import fixture, to_linear
from shared_surfaces import observe, measurements, fit_fields, warp_source, colour_mean
from conditional_sampler import joint_gate, codes
from geometry_selection import select_geometry, evidence_digest
from stable_support import support_at
from sampling_transport import transport
cv2.setNumThreads(1)
freeze = Q / 'independent-image-protocol-before-images.json'; assert not freeze.exists()
names = ['geometry_selection.py', 'stable_support.py', 'sampling_transport.py', 'independent_images.py']
sources = {name: hashlib.sha256((Q / name).read_bytes()).hexdigest() for name in names}
sources['QA0613/image_control.py'] = hashlib.sha256((OLD / 'image_control.py').read_bytes()).hexdigest()
freeze.write_text(json.dumps({'source_sha256': sources, 'seeds': [614901, 614902],
    'frozen_before_any_image_fixture_generation': True,
    'all_four_inputs_have_real_occluders_and_known_shadow_masks': True,
    'source1_old_base_aligns_left_surface_so_original_should_be_preferred': True,
    'other_sources_need_residual_correction_on_left_surface': True,
    'required_actual_target_colour_sources': 3, 'full_internal_and_external_joint_gate_codes': 2,
    'generated_controls_not_real_photography_or_training': True}, indent=2) + '\n')
root = Q / 'independent-images'; root.mkdir(exist_ok=False); reports = []
for seed in [614901, 614902]:
    dest = root / str(seed); dest.mkdir(); clock = time.monotonic()
    rgb, foreground, unknown, domain, truth = fixture(seed)
    bases = [np.eye(3) for _ in range(4)]; bases[1] = np.array([[1, 0, 1], [0, 1, 0], [0, 0, 1]], float)
    native = np.stack([to_linear(a) for a in rgb]); h, w = domain.shape
    original_pixels = []; old_rgb = []; known = []
    for i in range(4):
        p, mask, _, valid, _ = warp_source(native[i], foreground[i] | unknown[i], np.zeros_like(domain), bases[i], np.eye(3), domain.shape)
        original_pixels.append(p); old_rgb.append(np.rint(codes(p)).clip(0, 255).astype(np.uint8)); known.append(valid & ~mask)
        Image.fromarray(rgb[i]).save(dest / f'original-{i:02d}.png')
    ref = observe(old_rgb[0], known[0], ~known[0]); halo = cv2.dilate(domain.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    yy, xx = np.where(halo); query = np.column_stack((xx, yy)).astype(np.float32)
    sampled = np.zeros_like(native); allowed = np.zeros_like(foreground); fields_rows = []; chosen_planes = []
    for i in range(1, 4):
        obs = observe(old_rgb[i], known[i], ~known[i]); m, match = measurements(ref, obs); first = fit_fields(m, domain.shape)
        fields = select_geometry(m, first, domain.shape, expected_digest=evidence_digest(m, first, domain.shape))
        labels = np.full(domain.shape, -1, np.int16); labels[yy, xx] = support_at(fields, query)
        target_planes = []
        for j, model in enumerate(fields.get('models', [])):
            scope = labels == j
            if not model['accepted'] or not (scope & domain).any():
                continue
            result = transport(native[i], foreground[i] | unknown[i], np.zeros_like(domain), bases[i], model['matrix'],
                               [0, 0, w, h], known[i], scope, model['selection'], original_pixels[i])
            sampled[i, scope] = result['rgb'][scope]; allowed[i, scope] = result['eligible'][scope]
            target_planes.append(model)
        fields_rows.append({'source': i, 'matches': match, 'fields': fields,
                            'target_support': int(((labels >= 0) & domain).sum()),
                            'selection_modes': [p['selection'] for p in target_planes]})
        chosen_planes.append(target_planes)
    # Three actual target views must share a measured reference surface.
    common = set.intersection(*(set().union(*(set(p['discovery_reference_ids']) for p in planes)) for planes in chosen_planes))
    baseline = np.stack(original_pixels).mean(0, dtype=np.float32)
    result = colour_mean(sampled, allowed, domain, baseline)
    gate = joint_gate(sampled, allowed, domain, result['output'])
    original_preferred = any(p['selection'] == 'original' for p in chosen_planes[0])
    corrections_used = all(any(p['selection'] == 'candidate' for p in planes) for planes in chosen_planes[1:])
    error = float(np.abs(result['output'][domain] - truth[domain]).max())
    report = {'seed': seed, 'colour_pass': result['accepted'], 'joint': gate,
              'source1_original_preferred': original_preferred, 'source2_3_corrections_used': corrections_used,
              'common_original_reference_anchors': len(common), 'target_pixels': int(domain.sum()),
              'actual_minimum_colour_sources': int(allowed.sum(0)[domain].min()),
              'maximum_linear_RGB_error_to_known_target': error,
              'outside_requested_domain_unchanged': bool(np.array_equal(result['output'][~domain], baseline[~domain])),
              'all_inputs_have_occluders': all(a.any() for a in foreground),
              'source_SHA_after_generation': [hashlib.sha256(a.tobytes()).hexdigest() for a in rgb],
              'fields': fields_rows, 'seconds': time.monotonic() - clock,
              'peak_MiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576,
              'not_real_photo_or_model_training': True}
    report['passed'] = bool(result['accepted'] and gate['accepted'] and original_preferred and corrections_used
                            and len(common) >= 6 and error < 1e-6 and report['outside_requested_domain_unchanged'])
    (dest / 'first-result.json').write_text(json.dumps(report, indent=2) + '\n')
    Image.fromarray(np.rint(codes(baseline)).clip(0, 255).astype(np.uint8)).save(dest / 'before.png')
    Image.fromarray(np.rint(codes(result['output'])).clip(0, 255).astype(np.uint8)).save(dest / 'after.png')
    reports.append(report); print(seed, report['passed'], 'donors', report['actual_minimum_colour_sources'], 'error', error, flush=True)
    if not report['passed']:
        (root / 'first-results.json').write_text(json.dumps(reports, indent=2) + '\n')
        raise AssertionError('First independent controlled image result failed; retain it, do not overwrite')
(root / 'first-results.json').write_text(json.dumps(reports, indent=2) + '\n')
