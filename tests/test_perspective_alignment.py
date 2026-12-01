"""Exercise projective camera-pan alignment through the real local-clean job."""

import json
from pathlib import Path
import sys
import tempfile
import time
import unittest

import cv2
import numpy as np
from PIL import Image

from core import Library, digest
from imaging import Composer

sys.path.insert(0, str(Path(__file__).resolve().parent / 'baselines'))
from reproduce_long_v04 import scene


def camera_pan_sequence():
    """Render one static scene with a pinhole camera turning in place."""
    width, height = 640, 480
    center_x, center_y = (width - 1) / 2, (height - 1) / 2
    intrinsics = np.array([[500, 0, center_x], [0, 500, center_y], [0, 0, 1]])
    world = scene(58201, (1200, 900))
    world_to_reference = np.array([[1, 0, -280], [0, 1, -210], [0, 0, 1]])
    reference = world[210:210 + height, 280:280 + width].copy()
    frames = [reference]
    coverage = []
    source_domain = np.ones((height, width), dtype=np.float32)
    for yaw in (13, -14, 15, -16):
        angle = np.deg2rad(yaw)
        cosine, sine = np.cos(angle), np.sin(angle)
        rotation = np.array([[cosine, 0, sine], [0, 1, 0], [-sine, 0, cosine]])
        reference_to_source = intrinsics @ rotation @ np.linalg.inv(intrinsics)
        frames.append(cv2.warpPerspective(world, reference_to_source @ world_to_reference,
                                          (width, height)))
        valid = cv2.warpPerspective(source_domain, np.linalg.inv(reference_to_source),
                                    (width, height)) > .999
        coverage.append(float(valid.mean()))
    return frames, coverage


class PerspectiveAlignmentTests(unittest.TestCase):
    def render(self, library, frames):
        for i, frame in enumerate(frames):
            source = library.root / 'inbox' / f'camera-pan-{i}.png'
            Image.fromarray(frame).save(source)
            library.enqueue(source, source.name, 'generated camera pan fixture')
        library.pending.join()
        assets = library.rows('SELECT * FROM assets ORDER BY rowid')
        self.assertEqual(len(assets), len(frames))
        hashes = [digest(asset['path']) for asset in assets]
        composer = Composer(library)
        job_id = composer.submit({'ids': [asset['id'] for asset in assets],
                                  'mode': 'long', 'fusion': 'clean', 'align': True,
                                  'format': 'png', 'feather': .10,
                                  'clean_roi': [.35, .25, .65, .75]})
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            row = library.rows('SELECT * FROM jobs WHERE id=?', (job_id,))[0]
            if row['status'] in ('done', 'error') and not composer.busy.locked():
                self.assertEqual([digest(asset['path']) for asset in assets], hashes)
                self.assertFalse(list((library.root / 'exports').glob('.stack-*')))
                return row
            time.sleep(.02)
        self.fail('composition did not finish')

    def test_camera_pan_composes_partial_overlap_and_records_each_transform(self):
        frames, expected_coverage = camera_pan_sequence()
        self.assertTrue(all(.60 < fraction < .80 for fraction in expected_coverage))
        with tempfile.TemporaryDirectory() as folder:
            library = Library(Path(folder) / 'data')
            try:
                row = self.render(library, frames)
                self.assertEqual(row['status'], 'done', row['error'])
                output = Path(row['output'])
                with Image.open(output) as image:
                    self.assertEqual(image.format, 'PNG')
                    actual = np.array(image, dtype=np.float32)
                self.assertEqual(actual.shape, frames[0].shape)
                # The common central region should retain the reference scene.
                region = np.s_[120:360, 250:390]
                self.assertLess(np.abs(actual[region] - frames[0][region]).mean(), 2.)
                recipe = json.loads(output.with_suffix('.json').read_text())
                self.assertTrue(recipe['align'])
                self.assertEqual(recipe['clean_roi'], [.35, .25, .65, .75])
                self.assertEqual(len(recipe['alignment']), len(frames))
                for report, expected in zip(recipe['alignment'][1:], expected_coverage):
                    self.assertTrue(report['perspective_fallback'])
                    self.assertGreater(report['coverage_fraction'], .60)
                    self.assertLess(report['coverage_fraction'], .80)
                    self.assertAlmostEqual(report['coverage_fraction'], expected, delta=.015)
            finally:
                library.close()

    def test_unrelated_frame_cannot_publish_a_png(self):
        frames, _ = camera_pan_sequence()
        frames[1] = scene(59203)
        with tempfile.TemporaryDirectory() as folder:
            library = Library(Path(folder) / 'data')
            try:
                row = self.render(library, frames)
                self.assertEqual(row['status'], 'error')
                self.assertRegex(row['error'], '对齐|背景|匹配|视角|重叠')
                self.assertFalse(row['output'])
                self.assertEqual(list((library.root / 'exports').iterdir()), [])
            finally:
                library.close()
