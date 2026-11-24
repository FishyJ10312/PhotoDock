"""Retain the first diagnostic cache; write a separately bound safe scope."""
from pathlib import Path
import hashlib, json, sys
Q = Path(__file__).resolve().parent
sys.path[:0] = [str(Q)]
import numpy as np
from scoped_transport import store_transport

index = json.loads((Q / 'native-transport-index.json').read_text())
old = Path(index['path']); report = index['report']
prior = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in old.iterdir() if p.is_file()}
support = np.load(Q / 'probe/b/support.npy', mmap_mode='r')[21] == report['plane']
record = json.loads((Q / 'probe/b/21-fields.json').read_text())
meta = json.loads((Q.parents[1] / 'qa/v0607-cohort-continuity/cache/b/meta.json').read_text())
binding = dict(source_id=record['source_id'], source_sha256=record['raw_source_sha256'],
               reference_id=json.loads((Q.parents[1] / 'qa/v0608-region-cohorts/composed-pinned/b/request.json').read_text())['ids'][0],
               base_matrix=report['base_matrix'], delta_matrix=report['delta_local'],
               origin=meta['box'][:2], geometry_method_sha256=hashlib.sha256((Q / 'shared_surfaces.py').read_bytes()).hexdigest(),
               prior_diagnostic_cache_hashes=prior)
path, result = store_transport(Q / 'native-transport-scoped',
    np.load(old / 'rgb.npy'), np.load(old / 'excluded.npy'), np.load(old / 'manual-keep.npy'),
    np.load(old / 'valid.npy'), support, binding)
assert prior == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in old.iterdir() if p.is_file()}
result.update(scene='b', source_index=21, plane=report['plane'],
              old_diagnostic_cache_not_modified=True,
              old_cache_valid_was_native_footprint_not_surface_authorization=True,
              RGB_and_original_masks_bit_exact_previous_native_transport=True,
              geometry_is_not_colour_or_complete_subject_certification=True)
(Q / 'native-transport-scoped-index.json').write_text(json.dumps({'path': str(path), 'report': result}, indent=2) + '\n')
print(json.dumps({k: v for k, v in result.items() if k != 'contract'}, indent=2))
