"""Research cache contract: native validity is not surface authorization."""
from pathlib import Path
import hashlib
import json
import numpy as np
from shared_surfaces import signature


def array_sha(value):
    a = np.ascontiguousarray(value)
    header = json.dumps({'shape': a.shape, 'dtype': a.dtype.str}, sort_keys=True).encode()
    return hashlib.sha256(header + b'\0' + a.tobytes()).hexdigest()


def store_transport(root, rgb, excluded, manual_keep, native_valid, support, binding):
    """Store one jointly warped source, usable only on its verified surface.

    The caller supplies already transported RGB and masks with one geometry.
    These arrays are neither rewarped nor filtered. No RGB is certified clean
    by this function; later sampling must still exclude people and shadows.
    """
    shape = rgb.shape[:2]
    if rgb.dtype != np.float32 or rgb.shape != shape + (3,):
        raise ValueError('native-transport linear RGB required')
    arrays = {'rgb': rgb, 'excluded': excluded, 'manual-keep': manual_keep,
              'native-valid': native_valid, 'geometric-support': support}
    if any(a.shape != shape or a.dtype != np.bool_
           for a in [excluded, manual_keep, native_valid, support]):
        raise ValueError('bound boolean source masks and geometric support required')
    if not np.isfinite(rgb).all():
        raise ValueError('nonfinite native RGB')
    arrays['valid'] = native_valid & support
    hashes = {name: array_sha(a) for name, a in arrays.items()}
    contract = {'revision': 'scoped-native-transport-v1', 'arrays': hashes,
                'binding': binding,
                'producer_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    mask_bundle = hashlib.sha256(json.dumps(contract, sort_keys=True).encode()).hexdigest()
    key = signature(binding['source_id'], binding['source_sha256'], binding['reference_id'],
                    binding['base_matrix'], binding['delta_matrix'], mask_bundle)
    path = Path(root) / key
    if path.exists():
        previous = json.loads((path / 'contract.json').read_text())
        if previous != contract:
            raise ValueError('existing cache contract conflict')
        for name, digest in hashes.items():
            if array_sha(np.load(path / (name + '.npy'), mmap_mode='r')) != digest:
                raise ValueError('existing cache payload changed')
    else:
        path.mkdir(parents=True)
        for name, a in arrays.items():
            np.save(path / (name + '.npy'), a)
        (path / 'contract.json').write_text(json.dumps(contract, indent=2) + '\n')
    return path, {'binding': key, 'contract': contract,
                  'geometric_support_pixels': int(support.sum()),
                  'valid_pixels': int(arrays['valid'].sum()),
                  'valid_implies_verified_surface': True,
                  'does_not_certify_clean_colour_or_complete_removal': True}
