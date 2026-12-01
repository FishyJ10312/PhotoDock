"""Read and write the two on-disk formats of this harness (see README.md).

Source sequence   SRC/<name>/:    frames, optional labels.json + label maps, optional empty-scene shot
Result bundle     RESULT/<name>/: result.json, base, output and subject masks written by an engine
Test media never enters Git; both roots live in a temporary folder outside the repository.
"""
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

FRAME_SUFFIXES = ('.png', '.jpg', '.jpeg', '.tif', '.tiff')
RESERVED = ('clean', 'base', 'output')


class BundleError(ValueError):
    pass


def inside(root, relative):
    """Resolve a path named inside a JSON file; it may not leave its own folder."""
    if not isinstance(relative, str) or not relative:
        raise BundleError('path must be a non-empty string')
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if root != path and root not in path.parents:
        raise BundleError(f'path leaves its folder: {relative}')
    return path


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def read_rgb(path, size=None):
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise BundleError(f'cannot read image: {path}')
    if image.dtype == np.uint16:
        image = (image / 257.).round().astype(np.uint8)
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    image = np.ascontiguousarray(image[..., 2::-1])
    return fit(image, size, cv2.INTER_AREA)


def read_map(path, size=None):
    """A single-channel label or mask image, resized without inventing values."""
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image is None or image.dtype != np.uint8:
        raise BundleError(f'cannot read 8-bit map: {path}')
    if image.ndim == 3:
        image = image[..., 0]
    return fit(image, size, cv2.INTER_NEAREST)


def fit(image, size, interpolation):
    """size is (height, width) of the output the measurement runs in."""
    if size is None or image.shape[:2] == tuple(size):
        return image
    return cv2.resize(image, (size[1], size[0]), interpolation=interpolation)


def write_image(path, array):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = array if array.ndim == 2 else array[..., ::-1]
    if not cv2.imwrite(str(path), data):
        raise BundleError(f'cannot write image: {path}')


def frame_paths(folder):
    return sorted(p for p in Path(folder).iterdir()
                  if p.is_file() and p.suffix.lower() in FRAME_SUFFIXES and p.stem not in RESERVED)


def load_labels(folder):
    """labels.json, or None when the sequence has not been annotated."""
    path = Path(folder) / 'labels.json'
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding='utf-8'))
    expect = data.get('expect', {'status': 'done', 'warnings': []})
    if (not isinstance(data, dict) or type(data.get('main')) is not int or not 1 <= data['main'] < 255
            or not isinstance(data.get('frames', {}), dict) or not isinstance(expect, dict)
            or expect.get('status', 'done') not in ('done', 'refused', 'any')
            or not isinstance(expect.get('warnings', []), list)):
        raise BundleError(f'invalid labels.json in {folder}')
    frames = {name: inside(folder, relative) for name, relative in data.get('frames', {}).items()}
    clean = inside(folder, data['clean']) if data.get('clean') else None
    return {'main': data['main'], 'subjects': data.get('subjects', {}), 'frames': frames, 'clean': clean,
            'expect': {'status': expect.get('status', 'done'), 'warnings': list(expect.get('warnings', []))}}


def load_result(folder):
    """result.json with every path checked; raises BundleError on a malformed bundle."""
    folder = Path(folder)
    try:
        data = json.loads((folder / 'result.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise BundleError(f'no readable result.json in {folder}') from error
    if not isinstance(data, dict) or data.get('version') != 1 or data.get('status') not in ('done', 'refused'):
        raise BundleError('result.json needs version 1 and status done or refused')
    result = {'status': data['status'], 'message': data.get('message', ''),
              'warnings': list(data.get('warnings', [])), 'seconds': data.get('seconds', {}),
              'frames': list(data.get('frames', [])), 'subjects': [], 'instances': [], 'transforms': {}}
    if data['status'] == 'refused':
        return result
    count = len(result['frames'])
    result['base'], result['output'] = inside(folder, data.get('base')), inside(folder, data.get('output'))
    ids = set()
    for subject in data.get('subjects', []):
        sid = subject.get('id') if isinstance(subject, dict) else None
        if type(sid) is not int or sid in ids or not isinstance(subject.get('masks'), dict):
            raise BundleError('each subject needs a unique integer id and a masks object')
        ids.add(sid)
        masks = {}
        for frame, relative in subject['masks'].items():
            if not frame.isdigit() or int(frame) >= count:
                raise BundleError(f'subject {sid} names frame {frame} outside the sequence')
            masks[int(frame)] = inside(folder, relative)
        result['subjects'].append({'id': sid, 'name': str(subject.get('name', '')), 'masks': masks,
                                   'default': subject.get('default') is True, 'kept': subject.get('kept') is True})
    for instance in data.get('instances', []):
        subject = next((s for s in result['subjects'] if s['id'] == instance.get('subject')), None)
        if subject is None or instance.get('frame') not in subject['masks'] or not subject['kept']:
            raise BundleError('each instance must name a kept subject and one of its masked frames')
        result['instances'].append({'subject': subject['id'], 'frame': instance['frame']})
    for frame, matrix in data.get('transforms', {}).items():
        matrix = np.asarray(matrix, np.float64)
        if not frame.isdigit() or int(frame) >= count or matrix.shape != (2, 3) or not np.isfinite(matrix).all():
            raise BundleError('transforms must map a frame index to a finite 2x3 matrix')
        result['transforms'][int(frame)] = matrix
    return result
