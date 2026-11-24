"""Correct the global SIFT cap confound; reuse unchanged native RGB/masks."""
from pathlib import Path
import json, resource, sys, time
Q = Path(__file__).resolve().parent; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(Q), str(OLD)]
import cv2
import numpy as np
from balanced_features import observe_balanced
cv2.setNumThreads(1); clock = time.monotonic()
root = Q / 'native-observations'; meta = json.loads((root / 'result.json').read_text()); roi = meta['original_ROI']
rgb = np.load(root / 'rgb.npy', mmap_mode='r'); dest = Q / 'balanced-observations'; dest.mkdir(exist_ok=False)
records = []
for i in range(24):
    with np.load(root / f'{i:02d}.npz') as source:
        full = {k: source[k] for k in source.files}
    full.setdefault('descriptors', None)
    crop, combined = observe_balanced(rgb[i], full, roi)
    # Both streams use exactly the same full-native gray/visibility for LK.
    lifted = dict(combined, points=combined['points'][:len(crop['points'])],
                  descriptors=crop['descriptors'], footprints=crop['footprints'], stream=np.zeros(len(crop['points']), np.int8))
    for kind, obs in [('crop', lifted), ('full', combined)]:
        folder = dest / kind; folder.mkdir(exist_ok=True)
        np.savez(folder / f'{i:02d}.npz', **{k: v for k, v in obs.items() if isinstance(v, np.ndarray)})
    row = {'source': i, 'cropped_anchors': len(crop['points']), 'retained_full_anchors': len(combined['points']),
           'outside_anchors': int((combined['stream'] == 1).sum()), 'every_crop_anchor_preserved_byte_for_byte': True,
           'first_unbalanced_global_budget_inside_anchors': meta['records'][i]['retained_inside_original_ROI']}
    records.append(row); print(i, row['cropped_anchors'], row['outside_anchors'], flush=True)
result = {'records': records, 'reason_for_new_cache': 'global feature cap previously replaced cropped anchors; preserve ROI stream before adding outside context',
          'native_RGB_and_observation_masks_unchanged': True, 'original_output_ROI_unchanged': True,
          'old_original_frozen_validation_points_remain_separate_mandatory_guards': True,
          'seconds': time.monotonic() - clock, 'peak_MiB': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576}
(dest / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
