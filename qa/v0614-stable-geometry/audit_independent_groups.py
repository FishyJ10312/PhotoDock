"""Audit first generated results, using their frozen fields without refits."""
from pathlib import Path
import hashlib, itertools, json, sys
Q = Path(__file__).resolve().parent; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(Q), str(OLD)]
import cv2
import numpy as np
from image_control import fixture
from shared_surfaces import observe
from stable_support import support_at
protocol = json.loads((Q / 'independent-image-protocol-before-images.json').read_text())
for name in ['geometry_selection.py', 'stable_support.py', 'sampling_transport.py', 'independent_images.py']:
    assert hashlib.sha256((Q / name).read_bytes()).hexdigest() == protocol['source_sha256'][name]
reports = []
for seed in protocol['seeds']:
    first = json.loads((Q / 'independent-images' / str(seed) / 'first-result.json').read_text())
    rgb, foreground, unknown, domain, _ = fixture(seed)
    assert [hashlib.sha256(a.tobytes()).hexdigest() for a in rgb] == first['source_SHA_after_generation']
    reference = observe(rgb[0], ~foreground[0] & ~unknown[0], foreground[0] | unknown[0])
    halo = cv2.dilate(domain.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    yy, xx = np.where(halo); points = np.column_stack((xx, yy)).astype(np.float32)
    support = {}; nodes = []
    for row in first['fields']:
        labels = np.full(domain.shape, -1, np.int16); labels[yy, xx] = support_at(row['fields'], points)
        support[row['source']] = labels
        for j, model in enumerate(row['fields'].get('models', [])):
            if model['accepted']:
                nodes.append((row['source'], j, set(model['discovery_reference_ids'])))
    covered = np.zeros_like(domain); groups = []
    for a, b, c in itertools.combinations(nodes, 3):
        if len({a[0], b[0], c[0]}) != 3:
            continue
        common = a[2] & b[2] & c[2]
        if len(common) < 6:
            continue
        xy = reference['points'][sorted(common)]; eig = np.linalg.eigvalsh(np.cov(xy.T))
        if eig[0] < 1 or eig[0] / max(eig[1], 1e-12) < .04:
            continue
        region = halo & (support[a[0]] == a[1]) & (support[b[0]] == b[1]) & (support[c[0]] == c[1])
        covered |= region
        if (region & domain).any():
            groups.append({'sources': [a[0], b[0], c[0]], 'planes': [a[1], b[1], c[1]],
                           'common_2D_anchors': len(common), 'domain_pixels': int((region & domain).sum())})
    report = {'seed': seed, 'no_refit_or_method_change': True,
              'known_post_first_result_source_group_audit_not_another_blind_test': True,
              'original_source_bytes_match_first_result': True,
              'entire_original_domain_has_three_shared_2D_geometry_views': bool(covered[domain].all()),
              'entire_original_halo_has_three_shared_2D_geometry_views': bool(covered[halo].all()),
              'groups': groups}
    reports.append(report)
path = Q / 'independent-image-group-audit.json'; assert not path.exists()
path.write_text(json.dumps(reports, indent=2) + '\n')
print(json.dumps(reports, indent=2))
assert all(r['entire_original_domain_has_three_shared_2D_geometry_views'] and r['entire_original_halo_has_three_shared_2D_geometry_views'] for r in reports)
