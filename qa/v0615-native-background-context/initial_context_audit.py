"""Reproduce original failure and test whether reference0 can see it at all."""
from pathlib import Path
import argparse, json, sys
Q = Path(__file__).resolve().parent; W = Q.parents[1]; PRIOR = Q.parent / 'v0614-stable-geometry'
sys.path[:0] = [str(W), str(PRIOR)]
import cv2
import numpy as np
from PIL import Image
from brush_mask import rasterize_frame
from verified_inputs import verify_scene
parser = argparse.ArgumentParser(); parser.add_argument('--require-complete', action='store_true'); args = parser.parse_args()
inputs = verify_scene('b', compiled=True)
required = np.load(PRIOR / 'verified-transport/b/required.npy', mmap_mode='r')[23]
domain = np.load(PRIOR / 'exact-selection/b/domain.npy')
support = np.load(PRIOR / 'exact-selection/b/support.npy', mmap_mode='r')[23]
eligible = np.load(PRIOR / 'verified-transport/b/eligible.npy', mmap_mode='r')[23]
donors = np.load(PRIOR / 'final-sampling/actual-donors.npy', mmap_mode='r')[23]
must = required & domain; missing = must & (support < 0); no_group = must & eligible & ~donors
assert (int(must.sum()), int(missing.sum()), int(no_group.sum())) == (43208, 33136, 3024)
o = W / 'qa/v0608-region-cohorts/composed-pinned/b'; params = json.loads((o / 'request.json').read_text())
brush = params['remove_brush']; asset = params['ids'][0]; mask = np.array(Image.open(o / 'library/brush-tracks' / brush['tracking']['id'] / (asset + '.mask.png'))) > 0
tracked = rasterize_frame(brush, asset, mask.shape, base=mask)
others = []
for path in [W / 'qa/v0604-temporal-completion/reobserved/b/00.png', W / 'qa/v0611-evidence-contract/context-observation/b/00.png']:
    base = np.array(Image.open(path)) > 0; others.append(rasterize_frame(brush, asset, base.shape, base=base))
excluded = tracked | others[0] | others[1]
x, y, r, b = [150, 330, 1000, 680]
tracked_roi = tracked[y:b, x:r]; excluded_roi = excluded[y:b, x:r]
distance = cv2.distanceTransform((~excluded).astype(np.uint8), cv2.DIST_L2, 5)[y:b, x:r]
visible = np.load(W / 'qa/v0611-evidence-contract/visibility-candidate/b/completed-background-visible.npy', mmap_mode='r')
prior_allowed = np.load(W / 'qa/v0610-instance-ownership/whole-instance-candidate/b/eligible.npy', mmap_mode='r')
report = {'frozen_required': int(must.sum()), 'missing_geometry': int(missing.sum()), 'missing_group': int(no_group.sum()),
          'missing_geometry_inside_original_ref0_tracked_foreground': int((missing & tracked_roi).sum()),
          'missing_geometry_inside_original_ref0_conservative_anchor_exclusion': int((missing & excluded_roi).sum()),
          'missing_geometry_ref0_not_existing_background_visible': int((missing & ~visible[0]).sum()),
          'missing_geometry_ref0_not_existing_allowed_RGB': int((missing & ~prior_allowed[0]).sum()),
          'missing_geometry_anchor_margin_counts_not_a_new_gate': {str(v): int((missing & (distance <= v)).sum()) for v in [0, 12, 24, 48, 96]},
          'original_reference_occlusion_must_not_be_called_leaf_or_illumination_motion': True,
          'input_contract_fingerprint': inputs['fingerprint']}
dest = Q / 'initial-context'; dest.mkdir(exist_ok=False)
for name, value in [('required', must), ('missing-geometry', missing), ('missing-group', no_group),
                    ('ref0-tracked-FG', tracked_roi), ('ref0-anchor-exclusion', excluded_roi), ('ref0-anchor-distance', distance)]:
    np.save(dest / (name + '.npy'), value)
(dest / 'result.json').write_text(json.dumps(report, indent=2) + '\n'); print(json.dumps(report, indent=2), flush=True)
if args.require_complete:
    assert not missing.any() and not no_group.any(), 'B23 complete photographer-required background cannot be sampled under original support'
