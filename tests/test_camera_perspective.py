"""End-to-end known camera perspective plus independently changing water."""
import hashlib
import json
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from core import Library, digest
from imaging import Composer, align_to, linear, encode
from tests.test_balanced_alignment import fountain_control


def perspective_control():
    reference, _, _ = fountain_control(61357)
    raw = reference.copy()
    raw[400:] = np.random.default_rng(61361).integers(0, 256, raw[400:].shape, np.uint8)
    intrinsics = np.float64([[1000, 0, 600], [0, 1000, 400], [0, 0, 1]])
    frames, poses = [reference], [np.eye(3)]
    for yaw, pitch in ((1.1, .8), (-.7, -1.0)):
        y, x = np.deg2rad([yaw, pitch])
        ry = np.array([[np.cos(y), 0, np.sin(y)], [0, 1, 0], [-np.sin(y), 0, np.cos(y)]])
        rx = np.array([[1, 0, 0], [0, np.cos(x), -np.sin(x)], [0, np.sin(x), np.cos(x)]])
        camera = intrinsics @ rx @ ry @ np.linalg.inv(intrinsics)
        frames.append(cv2.warpPerspective(raw, camera, (1200, 800), borderMode=cv2.BORDER_REFLECT101))
        poses.append(np.linalg.inv(camera))
    return frames, poses


class CameraPerspectiveTests(unittest.TestCase):
    def test_actual_composer_preserves_known_background_pose_and_water_average(self):
        frames, expected = perspective_control()
        with tempfile.TemporaryDirectory() as folder:
            library = Library(Path(folder) / 'data')
            try:
                ids, hashes = [], []
                for i, image in enumerate(frames):
                    path = library.root / ('generated-%d.png' % i)
                    Image.fromarray(image).save(path)
                    ids.append('generated-%d' % i)
                    hashes.append(digest(path))
                    library.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,backup) VALUES(?,?,?,?,?,?,?,?,?,?)',
                                    (ids[-1], hashes[-1], path.name, str(path), path.stat().st_size,
                                     '', '', 'generated camera/water control', 'photo', 'disabled'))
                composer = Composer(library)
                jid = composer.submit({'ids': ids, 'align': True, 'fusion': 'smooth', 'format': 'png'})
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    job = library.rows('SELECT * FROM jobs WHERE id=?', (jid,))[0]
                    if job['status'] in ('done', 'error') and not composer.busy.locked():
                        break
                    time.sleep(.02)
                self.assertEqual(job['status'], 'done', job['error'])
                recipe = json.loads(Path(job['output']).with_suffix('.json').read_text())
                self.assertTrue(recipe['align'])
                probes = np.float32([[0, 0], [1199, 0], [0, 799], [1199, 799], [600, 400]])[None]
                for i, truth in enumerate(expected[1:], 1):
                    matrix = np.asarray(recipe['transforms'][i])
                    self.assertEqual(matrix.shape, (3, 3))
                    error = np.linalg.norm(cv2.perspectiveTransform(probes, matrix)[0] -
                                           cv2.perspectiveTransform(probes, truth)[0], axis=1)
                    self.assertLess(float(error.max()), .25)
                    report = recipe['alignment'][i]
                    self.assertTrue(report['background_perspective_fallback'])
                    self.assertGreaterEqual(report['confirmed_background_tiles'], 6)
                actual = np.asarray(Image.open(job['output']).convert('RGB'))
                expected_water = encode(sum(cv2.warpPerspective(linear(image), matrix, (1200, 800),
                                                                 flags=cv2.INTER_LINEAR)
                                            for image, matrix in zip(frames, expected)) / 3)
                water = np.s_[550:700, 450:750]
                self.assertLess(float(np.abs(actual[water].astype(float) - expected_water[water]).mean()), 1.5)
                self.assertGreater(float(np.abs(actual[water].astype(float) - frames[0][water]).mean()), 10)
                self.assertEqual([digest(library.root / ('generated-%d.png' % i)) for i in range(3)], hashes)
            finally:
                library.close()

    def test_correspondence_free_reference_is_not_rescued_by_perspective(self):
        from camera_perspective import CameraPerspective
        from stacking import AlignmentReference
        reference = np.zeros((480, 640, 3), np.uint8)
        source = np.random.default_rng(61403).integers(0, 256, reference.shape, np.uint8)
        before = hashlib.sha256(reference.tobytes() + source.tobytes()).hexdigest()
        candidate = CameraPerspective(AlignmentReference(reference))
        with self.assertRaises(ValueError):
            candidate.estimate(source)
        self.assertEqual(before, hashlib.sha256(reference.tobytes() + source.tobytes()).hexdigest())

    def test_degenerate_fit_never_reaches_a_perspective_warp(self):
        from camera_perspective import CameraPerspective
        with patch('camera_perspective.cv2.findHomography',
                   return_value=(np.zeros((3,3)),np.ones((60,1),np.uint8))):
            with self.assertRaises(ValueError):
                CameraPerspective._fit(np.zeros((60,2),np.float32),np.zeros((60,2),np.float32))

    def test_large_zoom_and_camera_shift_are_rejected(self):
        from camera_perspective import CameraPerspective
        from stacking import AlignmentReference
        reference,_,_=fountain_control()
        candidate=CameraPerspective(AlignmentReference(reference))
        for matrix in (np.float64([[1.2,0,0],[0,1.2,0],[0,0,1]]),
                       np.float64([[1,0,300],[0,1,0],[0,0,1]])):
            with self.assertRaises(ValueError):
                candidate.estimate(cv2.warpPerspective(reference,matrix,(1200,800)))

    def test_two_broad_conflicting_motions_cannot_be_promoted_by_perspective(self):
        from camera_perspective import CameraPerspective
        from stacking import AlignmentReference
        from tests.test_motion_conflict import pair
        for axis in ('vertical','horizontal'):
            reference,source,_,_,_=pair(61409,axis)
            cache=AlignmentReference(reference)
            with self.assertRaisesRegex(ValueError,'冲突运动'):
                align_to(reference,source,linear_output=True,reference_cache=cache,
                         camera_perspective=CameraPerspective(cache))


if __name__ == '__main__':
    unittest.main()
