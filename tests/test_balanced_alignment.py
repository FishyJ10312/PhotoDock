"""Generated busy-water controls with known camera motion, not photo accuracy."""
import hashlib
import unittest

import cv2
import numpy as np

from stacking import AlignmentReference, estimate_alignment


def fountain_control(seed=61291):
    rng = np.random.default_rng(seed)
    height, width = 800, 1200
    stone = cv2.GaussianBlur(rng.normal(127, 22, (height, width)).astype(np.float32),
                           (0, 0), .7)
    stone[:170] = cv2.GaussianBlur(rng.normal(127, 48, (170, width)).astype(np.float32),
                                 (0, 0), .7)
    reference = np.repeat(np.clip(stone, 0, 255).astype(np.uint8)[:, :, None], 3, axis=2)
    source = reference.copy()
    reference[400:] = rng.integers(0, 256, reference[400:].shape, np.uint8)
    source[400:] = rng.integers(0, 256, source[400:].shape, np.uint8)
    camera = np.float64([[1, 0, 8.2], [0, 1, -5.6]])
    source = cv2.warpAffine(source, camera, (width, height), borderMode=cv2.BORDER_REFLECT101)
    return reference, source, cv2.invertAffineTransform(camera)


class BalancedAlignmentTests(unittest.TestCase):
    def test_faint_distributed_background_is_not_starved_by_changing_water(self):
        for seed in (61291, 61297, 61301):
            with self.subTest(seed=seed):
                reference, source, truth = fountain_control(seed)
                before = hashlib.sha256(reference.tobytes() + source.tobytes()).hexdigest()
                matrix, report = estimate_alignment(reference, source)
                probes = np.float32([[0, 0], [1199, 0], [0, 799], [1199, 799], [600, 400]])
                error = np.linalg.norm(cv2.transform(probes[None], matrix)[0] -
                                       cv2.transform(probes[None], truth)[0], axis=1)
                self.assertLess(float(error.max()), .25, report)
                self.assertEqual(before, hashlib.sha256(reference.tobytes() + source.tobytes()).hexdigest())

    def test_black_video_leader_cannot_claim_a_camera_pose(self):
        reference, source, _ = fountain_control()
        reference[:] = 0
        with self.assertRaisesRegex(ValueError, '主图.*(全黑|纯色)'):
            estimate_alignment(reference, source)

    def test_unrelated_water_and_flat_source_still_fail(self):
        rng = np.random.default_rng(61319)
        reference = rng.integers(0, 256, (480, 640, 3), np.uint8)
        source = rng.integers(0, 256, reference.shape, np.uint8)
        cache = AlignmentReference(reference)
        for other in (source, np.full_like(source, 127)):
            with self.assertRaises(ValueError):
                estimate_alignment(reference, other, reference_cache=cache)


if __name__ == '__main__':
    unittest.main()
