"""Generated Composer integration test for perspective coverage boundaries."""

import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from core import Library, digest
from imaging import Composer, encode, linear


class CoverageTransitionTests(unittest.TestCase):
    width, height = 640, 384
    poster_top = 160
    seam = 280
    roi = [.2, .15, .85, .85]

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.library = Library(Path(self.temp.name) / 'data')
        self.addCleanup(self.library.close)
        self.frames = []
        # Before the fifth observation, MAD clipping is off. Its arrival makes
        # the existing bright fourth observation an outlier inside the ROI.
        for index, code in enumerate((74, 78, 80, 165, 76)):
            frame = np.full((self.height, self.width, 3), code, np.uint8)
            frame[self.poster_top:] = encode(linear(frame[self.poster_top:]) + .24)
            frame[0, 0] = index
            self.frames.append(frame)
            path = self.library.root / 'inbox' / f'coverage-{index}.png'
            Image.fromarray(frame).save(path)
            self.library.enqueue(path, path.name, 'generated coverage fixture')
        self.library.pending.join()
        self.assets = self.library.rows('SELECT * FROM assets ORDER BY rowid')
        self.hashes = [digest(asset['path']) for asset in self.assets]
        self.assertEqual(len(self.assets), len(self.frames))
        self.composer = Composer(self.library)

    def render(self, *, perspective, feather):
        def align(reference, candidate, *, diagnostics, **options):
            index = int(candidate[0, 0, 0])
            valid = np.ones(candidate.shape[:2], bool)
            valid[:, :self.seam if index == 4 else 60] = False
            diagnostics.update(perspective_fallback=perspective,
                               coverage_fraction=float(valid.mean()))
            matrix = np.eye(3) if perspective else np.eye(3)[:2]
            return linear(candidate), valid, matrix.tolist()

        with patch('imaging.align_to', side_effect=align):
            job_id = self.composer.submit(dict(
                ids=[asset['id'] for asset in self.assets], mode='long',
                fusion='clean', align=True, format='png', clean_roi=self.roi,
                feather=feather))
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                job = self.library.rows('SELECT * FROM jobs WHERE id=?', (job_id,))[0]
                if job['status'] in ('done', 'error') and not self.composer.busy.locked():
                    break
                time.sleep(.02)
            else:
                self.fail('composition did not finish')

        self.assertEqual(job['status'], 'done', job['error'])
        self.assertFalse(list((self.library.root / 'exports').glob('.stack-*')))
        output = Path(job['output'])
        with Image.open(output) as image:
            self.assertEqual(image.format, 'PNG')
            actual = np.array(image)
        return actual, json.loads(output.with_suffix('.json').read_text())

    def test_perspective_coverage_smooths_both_paths_without_softening_the_poster(self):
        for feather in (0., .10):
            with self.subTest(feather=feather):
                old, old_recipe = self.render(perspective=False, feather=feather)
                result, recipe = self.render(perspective=True, feather=feather)
                self.assertNotIn('coverage_transition', old_recipe['fusion_report'])

                # The two rows cross the same coverage boundary, one in the
                # ordinary mean and the other in the local robust-clean path.
                for y, minimum_old_jump in ((24, 4), (110, 15)):
                    prior = abs(int(old[y, self.seam, 0]) - int(old[y, self.seam - 1, 0]))
                    jump = abs(int(result[y, self.seam, 0]) - int(result[y, self.seam - 1, 0]))
                    self.assertGreaterEqual(prior, minimum_old_jump)
                    self.assertLessEqual(jump, 2)

                width = recipe['fusion_report']['coverage_transition']['width_pixels']
                self.assertGreater(width, 0)
                transition = slice(max(0, self.seam - width - 1), self.seam + width + 2)
                for y in (24, 110):
                    before = np.abs(np.diff(old[y, transition, 0].astype(np.int16)))
                    after = np.abs(np.diff(result[y, transition, 0].astype(np.int16)))
                    self.assertLess(after.max(), before.max(), 'the hard step moved within the band')

                edge = self.poster_top
                x = slice(self.seam - 2, self.seam + 3)
                contrast = linear(result[edge, x]) - linear(result[edge - 1, x])
                np.testing.assert_allclose(contrast, .24, atol=.012)
                np.testing.assert_array_equal(result[:, :40], self.frames[0][:, :40])
                np.testing.assert_array_equal(result[:, 400:520], old[:, 400:520])
                self.assertEqual((recipe['coverage_min'], recipe['coverage_max']), (1, 5))

        self.assertEqual([digest(asset['path']) for asset in self.assets], self.hashes)
