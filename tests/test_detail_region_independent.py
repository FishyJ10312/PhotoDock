"""Independent detail-stream controls, generated data only; no detector eval.

The quality case uses the real global and native estimators and actual Composer.
Only semantic masks are supplied by an explicitly generated oracle. Unit/fault
tests never claim alignment quality from an injected matrix or an injected error.
"""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import Library, digest
from detail_fusion import DetailRegion, sample_region
from imaging import Composer, encode, linear


def fingerprint(path):
    path = Path(path)
    stat = path.stat()
    return (str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns,
            stat.st_ino, digest(path))


def texture(seed, shape):
    h, w = shape
    rng = np.random.default_rng(seed)
    rgb = cv2.GaussianBlur(rng.integers(20, 225, (h, w, 3), dtype=np.uint8), (5, 5), .85)
    for _ in range(180):
        x, y = rng.integers(12, w - 25), rng.integers(12, h - 25)
        color = tuple(map(int, rng.integers(30, 230, 3)))
        cv2.line(rgb, (int(x), int(y)), (int(x + 19), int(y + 13)), color, 2)
    return rgb


def two_plane_sequence():
    """A known physical-plane chart, with moving water outside detail selection."""
    h, w = 960, 1440
    background = texture(460811, (h, w))
    foreground = texture(460823, (h, w))
    # The plane boundary stays outside the selected interior during all motions.
    px0, py0, px1, py1 = 620, 390, 1110, 875
    for center in ((755, 610), (975, 610)):
        for radius in (27, 53, 83):
            cv2.circle(foreground, center, radius, (32, 55, 78), 2)
        for angle in range(0, 360, 30):
            delta = np.rint(np.array([np.cos(angle*np.pi/180), np.sin(angle*np.pi/180)])*83).astype(int)
            cv2.line(foreground, center, tuple(np.array(center)+delta), (45, 75, 110), 1)
    plane = np.zeros((h, w), np.float32)
    plane[py0:py1, px0:px1] = 1
    roi = [650/w, 420/h, 1080/w, 845/h]
    bounds = (650, 420, 1080, 845)
    movements = ((0, 0, 0, 0), (1.25, -.8, 4, 1), (-1.4, .6, 5, -1),
                 (.4, 1.1, 3, 2), (-.9, -.7, 6, -2), (1.2, .5, 4, -2), (-.5, 1.3, 5, 2))
    frames, known_local = [], []
    yy, xx = np.indices((140, 500))
    for index, (gx, gy, lx, ly) in enumerate(movements):
        background_i = background.copy()
        wave = np.clip(70 + 35*np.sin(xx*.045 + index*.9) + 18*np.cos(yy*.073-index*.7), 0, 255)
        background_i[790:930, 70:570] = np.stack((wave*.7, wave*.9, wave), axis=-1).astype(np.uint8)
        global_matrix = np.float64([[1, 0, gx], [0, 1, gy]])
        local_forward = global_matrix.copy()
        local_forward[:, 2] += [lx, ly]
        source = cv2.warpAffine(background_i, global_matrix, (w, h), flags=cv2.INTER_LINEAR)
        near = cv2.warpAffine(foreground, local_forward, (w, h), flags=cv2.INTER_LINEAR)
        occupied = cv2.warpAffine(plane, local_forward, (w, h), flags=cv2.INTER_LINEAR) > .999
        source[occupied] = near[occupied]
        frames.append(source)
        known_local.append(cv2.invertAffineTransform(local_forward))
    return frames, known_local, roi, bounds


@contextmanager
def generated_library(frames):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        sources = root / 'generated-sources'
        sources.mkdir()
        lib = Library(root / 'data')
        try:
            for index, rgb in enumerate(frames):
                source = sources / f'generated-{index}.png'
                Image.fromarray(rgb).save(source)
                owned = lib.root / 'inbox' / source.name
                shutil.copy2(source, owned)
                lib.enqueue(owned, owned.name, 'generated independent detail control, not photography')
            lib.pending.join()
            assets = lib.rows('SELECT * FROM assets ORDER BY rowid')
            assert len(assets) == len(frames)
            yield lib, assets, list(sorted(sources.iterdir()))
        finally:
            lib.close()


def generated_masker(instances, after_predict=None):
    class GeneratedSemanticOracle:
        def __init__(self, **options):
            self.options, self.calls, self.closed, self.source_masks = options, 0, False, []
            self.transforms = []
            instances.append(self)

        def set_reference_transform(self, matrix):
            self.transforms.append(np.asarray(matrix).copy())

        def predict(self, rgb):
            # Exact generated magenta markers, never a claim of person recall.
            mask = np.all(rgb == [245, 4, 241], axis=-1)
            mask.setflags(write=False)
            self.source_masks.append((mask, hashlib.sha256(mask.tobytes()).hexdigest()))
            self.calls += 1
            if after_predict:
                after_predict(self)
            return mask

        def recipe(self):
            return {'generated_semantic_oracle': True, 'real_detector_evaluated': False,
                    'model_training': False, 'predict_calls': self.calls}

        def close(self):
            self.closed = True
    return GeneratedSemanticOracle


class DetailRegionIndependentTests(unittest.TestCase):
    def render(self, composer, payload, timeout=90):
        jid = composer.submit(payload)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = composer.lib.rows('SELECT * FROM jobs WHERE id=?', (jid,))[0]
            if job['status'] in ('done', 'error') and not composer.busy.locked():
                return job
            time.sleep(.01)
        self.fail('generated Composer did not finish')

    def params(self, assets, **extra):
        return dict(ids=[a['id'] for a in assets], mode='long', fusion='clean', align=True,
                    remove_people=True, preserve_motion=True, format='png', feather=.08, **extra)

    def test_per_pixel_three_samples_main_mask_skip_and_invalid_fallback(self):
        shape, bounds = (17, 23, 3), (3, 4, 18, 13)
        stream = DetailRegion(shape, bounds, 0, 5)
        rng = np.random.default_rng(460901)
        original = rng.uniform(.01, .8, shape).astype(np.float32)
        output = original.copy()
        independent_acc = np.zeros(stream.shape, np.float32)
        independent_count = np.zeros(stream.shape[:2], np.uint16)
        observations = []
        try:
            for index in range(4):
                pixels = np.full(stream.shape, .1*(index+1), np.float32)
                valid = np.ones(stream.shape[:2], bool)
                exclude = np.zeros_like(valid)
                # Columns deliberately have 0,1,2,3,4 independently observed sources.
                for column in range(5):
                    allowed = index in tuple(range(1, 1+column)) if column < 4 else True
                    exclude[:, column] = not allowed
                valid[:, 5] = index < 2
                pixels[~valid] = np.nan
                pixels.setflags(write=False); valid.setflags(write=False); exclude.setflags(write=False)
                observations.append((pixels, valid, exclude,
                    [hashlib.sha256(value.tobytes()).hexdigest() for value in (pixels, valid, exclude)]))
                keep = valid & ~exclude
                independent_acc += np.where(keep[..., None], pixels, 0)
                independent_count += keep
                stream.add(index, pixels, valid, exclude, np.eye(2, 3), {'generated': True})
            stream.add(4, None, None, None, diagnostic={'reason': 'generated rejected local fit'})
            report = stream.finish(output)
            expected = original.copy()
            target = expected[4:13, 3:18]
            supported = independent_count >= 3
            mean = independent_acc / np.maximum(independent_count, 1)[..., None]
            target[supported] = mean[supported]
            np.testing.assert_array_equal(output, expected)
            np.testing.assert_array_equal(stream.count, independent_count)
            self.assertEqual(report['accepted_frames'], 4)
            self.assertEqual(report['adopted_pixels'], int(supported.sum()))
            self.assertEqual(report['under_supported_pixels'], int((~supported).sum()))
            self.assertFalse(report['records'][4]['accepted'])
            # Column3 excludes the main frame but reaches3; it is not reference RGB.
            np.testing.assert_allclose(output[5:12, 6], .3, atol=1e-7)
            self.assertFalse(report['inpainting'])
            for pixels, valid, exclude, hashes in observations:
                self.assertEqual(hashes, [hashlib.sha256(value.tobytes()).hexdigest()
                                         for value in (pixels, valid, exclude)])
        finally:
            stream.close()
        self.assertIsNone(stream.acc); self.assertIsNone(stream.count)

    def test_feather_zero_and_under_supported_locations_never_written(self):
        shape, bounds = (33, 49, 3), (9, 7, 35, 26)
        stream = DetailRegion(shape, bounds, .2, 5)
        rng = np.random.default_rng(460903)
        output = rng.uniform(.01, .9, shape).astype(np.float32)
        before = output.copy()
        samples = []
        try:
            for index in range(5):
                pixels = rng.uniform(.02, .8, stream.shape).astype(np.float32)
                valid = np.ones(stream.shape[:2], bool); excluded = np.zeros_like(valid)
                excluded[5:10, 7:12] = index < 3
                stream.add(index, pixels, valid, excluded)
                samples.append((pixels, excluded))
            counts = sum((~mask).astype(np.uint16) for _, mask in samples)
            acc = sum(np.where(~mask[..., None], pixels, 0) for pixels, mask in samples)
            yy, xx = np.indices(stream.shape[:2])
            distance = np.minimum.reduce([xx, stream.shape[1]-1-xx, yy, stream.shape[0]-1-yy])
            alpha = np.clip(distance/(min(stream.shape[:2])*.2), 0, 1).astype(np.float32)
            alpha = alpha*alpha*(3-2*alpha)
            alpha *= counts >= 3
            expected = before.copy(); target = expected[7:26, 9:35]
            active = alpha > 0
            local = acc/np.maximum(counts, 1)[..., None]
            target[active] = local[active]*alpha[active, None]+target[active]*(1-alpha[active, None])
            report = stream.finish(output)
            np.testing.assert_array_equal(output, expected)
            np.testing.assert_array_equal(output[7:26, 9:35][~active], before[7:26, 9:35][~active])
            self.assertEqual(report['adopted_pixels'], int(active.sum()))
        finally:
            stream.close()

    def test_region_uses_single_linear_raw_sample_and_same_mask_matrix(self):
        rng = np.random.default_rng(460907)
        raw = rng.integers(0, 256, (79, 101, 3), dtype=np.uint8)
        mask = np.zeros(raw.shape[:2], bool); mask[12:50, 20:65] = True; mask[23:29, 34:40] = False
        raw.setflags(write=False); mask.setflags(write=False)
        snapshots = (hashlib.sha256(raw.tobytes()).hexdigest(), hashlib.sha256(mask.tobytes()).hexdigest())
        bounds = (0, 2, 50, 39)
        matrices = [(np.float64([[1, 0, -2], [0, 1, 3]]), True)]
        for angle, tx, ty in ((0, .49, -3.37), (.7, -5.35, .73), (-1.2, .515625, -.484375)):
            matrix = cv2.getRotationMatrix2D((50.5, 39.5), angle, 1.002)
            matrix[:, 2] += [tx, ty]
            matrices.append((matrix, False))
        for matrix, integer_sampling in matrices:
            original_matrix = matrix.copy(); matrix.setflags(write=False)
            pixels, valid, excluded = sample_region(raw, mask, matrix, bounds)
            full = cv2.warpAffine(linear(raw), matrix, (101, 79), flags=cv2.INTER_LINEAR)
            full_valid = cv2.warpAffine(np.ones(mask.shape, np.float32), matrix, (101, 79), flags=cv2.INTER_LINEAR) > .999
            full_excluded = cv2.warpAffine(mask.astype(np.float32), matrix, (101, 79), flags=cv2.INTER_LINEAR) > 0
            if integer_sampling:
                np.testing.assert_array_equal(pixels, full[2:39, :50])
            else:
                # Different regional destination coordinates cause at most
                # 3.28e-6 float warp roundoff in these controls (record retained).
                # This floor permits no 1/32 geometric-step error; coverage,
                # exclusion and final 8-bit samples remain exactly equal.
                np.testing.assert_allclose(pixels, full[2:39, :50], atol=4e-6, rtol=0)
            np.testing.assert_array_equal(encode(pixels), encode(full[2:39, :50]))
            np.testing.assert_array_equal(valid, full_valid[2:39, :50])
            np.testing.assert_array_equal(excluded, full_excluded[2:39, :50])
            np.testing.assert_array_equal(matrix, original_matrix)
            wrong = linear(cv2.warpAffine(raw, matrix, (101, 79), flags=cv2.INTER_LINEAR))[2:39, :50]
            if not integer_sampling:
                self.assertGreater(float(np.abs(pixels[valid]-wrong[valid]).mean()), .005)
        self.assertEqual(snapshots, (hashlib.sha256(raw.tobytes()).hexdigest(), hashlib.sha256(mask.tobytes()).hexdigest()))

    def test_invalid_or_incomplete_samples_reject_and_release(self):
        stream = DetailRegion((9, 11, 3), (2, 1, 8, 7), .1, 5)
        pixels = np.ones(stream.shape, np.float32)
        valid = np.ones(stream.shape[:2], bool); exclude = ~valid
        try:
            with self.assertRaises(ValueError): stream.add(1, pixels, valid, exclude)
            with self.assertRaises(ValueError): stream.add(0, pixels, valid.astype(np.uint8), exclude)
            invalid = pixels.copy(); invalid[1, 2] = np.nan
            with self.assertRaises(ValueError): stream.add(0, invalid, valid, exclude)
            with self.assertRaises(ValueError): stream.finish(np.zeros((9, 11, 3), np.float32))
            self.assertEqual(stream.seen, 0)
            raw = np.zeros((9, 11, 3), np.uint8)
            with self.assertRaises(ValueError): sample_region(raw, np.zeros((9, 11), np.uint8), np.eye(2, 3), (2, 1, 8, 7))
            with self.assertRaises(ValueError): sample_region(raw, np.zeros((9, 11), bool), np.full((2, 3), np.nan), (2, 1, 8, 7))
        finally:
            stream.close()
        self.assertIsNone(stream.acc); self.assertIsNone(stream.count)

    def test_real_generated_composer_local_quality_global_water_and_model_unchanged(self):
        frames, known_local, roi, bounds = two_plane_sequence()
        instances = []
        with generated_library(frames) as (lib, assets, sources):
            originals = [Path(a['path']) for a in assets]
            snapshot = [fingerprint(p) for p in sources+originals]
            settings = lib.config_path.read_bytes()
            composer = Composer(lib)
            with patch('people_mask.PersonMasker', generated_masker(instances)):
                baseline_job = self.render(composer, self.params(assets, detail_roi=None))
                self.assertEqual(baseline_job['status'], 'done', baseline_job['error'])
                detail_job = self.render(composer, self.params(assets, detail_roi=roi))
                self.assertEqual(detail_job['status'], 'done', detail_job['error'])
            with Image.open(baseline_job['output']) as image: before = np.array(image)
            with Image.open(detail_job['output']) as image: after = np.array(image)
            old_recipe = json.loads(Path(baseline_job['output']).with_suffix('.json').read_text())
            recipe = json.loads(Path(detail_job['output']).with_suffix('.json').read_text())
            self.assertEqual(recipe['transforms'], old_recipe['transforms'])
            self.assertEqual(recipe['alignment'], old_recipe['alignment'])
            self.assertEqual(recipe['inputs'], old_recipe['inputs'])
            self.assertEqual(recipe['detail_roi'], roi)
            x0, y0, x1, y1 = bounds
            outside = np.ones(before.shape[:2], bool); outside[y0:y1, x0:x1] = False
            np.testing.assert_array_equal(after[outside], before[outside])
            # Independent ordered global integration, not the detail accumulator.
            acc = linear(frames[0]).copy(); counts = np.ones(frames[0].shape[:2], np.float32)
            for raw, matrix in zip(frames[1:], recipe['transforms'][1:]):
                matrix = np.asarray(matrix)
                warped = cv2.warpAffine(linear(raw), matrix, (1440, 960), flags=cv2.INTER_LINEAR)
                valid = cv2.warpAffine(np.ones(counts.shape, np.float32), matrix, (1440, 960), flags=cv2.INTER_LINEAR) > .999
                acc += np.where(valid[..., None], warped, 0); counts += valid
            mean = encode(acc/counts[..., None])
            np.testing.assert_array_equal(after[790:930, 70:570], mean[790:930, 70:570])
            detail = recipe['fusion_report']['static_detail_region']
            self.assertGreaterEqual(detail['accepted_frames'], 3)
            self.assertGreater(detail['adopted_pixels'], 0)
            # Ideal uses the known physical-plane transforms, never fitted deltas.
            ideal_acc = np.zeros((y1-y0, x1-x0, 3), np.float32)
            ideal_count = np.zeros((y1-y0, x1-x0), np.float32)
            for record in detail['records']:
                if not record['accepted']: continue
                index = record['frame']; matrix = known_local[index]
                sampled = cv2.warpAffine(linear(frames[index]), matrix, (1440, 960), flags=cv2.INTER_LINEAR)[y0:y1, x0:x1]
                valid = (cv2.warpAffine(np.ones((960, 1440), np.float32), matrix, (1440, 960), flags=cv2.INTER_LINEAR) > .999)[y0:y1, x0:x1]
                ideal_acc += np.where(valid[..., None], sampled, 0); ideal_count += valid
            ideal = encode(ideal_acc/np.maximum(ideal_count, 1)[..., None])
            core = np.s_[70:-70, 70:-70]
            before_error = float(np.abs(before[y0:y1, x0:x1][core].astype(float)-ideal[core]).mean())
            after_error = float(np.abs(after[y0:y1, x0:x1][core].astype(float)-ideal[core]).mean())
            self.assertGreater(before_error, 1)
            self.assertLess(after_error, before_error*.5)
            self.assertLess(after_error, 1.5)
            self.assertEqual([model.calls for model in instances], [len(frames), len(frames)])
            self.assertTrue(all(model.closed for model in instances))
            for model in instances:
                for mask, mask_sha in model.source_masks:
                    self.assertEqual(hashlib.sha256(mask.tobytes()).hexdigest(), mask_sha)
            self.assertEqual(snapshot, [fingerprint(p) for p in sources+originals])
            self.assertEqual(settings, lib.config_path.read_bytes())
            self.assertFalse(list((lib.root/'exports').glob('.*-*')))
            print('GENERATED_DETAIL_ORACLE '+json.dumps({'generated_only': True,
                'real_photo_quality_or_detection_accuracy': False, 'before_mae_srgb_codes': before_error,
                'after_mae_srgb_codes': after_error, 'accepted_frames': detail['accepted_frames'],
                'outside_roi_bit_exact': True, 'global_transforms_unchanged': True,
                'source_and_archive_fingerprints_unchanged': True}, sort_keys=True))

    def test_none_does_not_allocate_or_call_native_helper(self):
        base = texture(460929, (320, 480))
        frames = [cv2.warpAffine(base, np.float64([[1, 0, i*.5], [0, 1, i*.2]]), (480, 320)) for i in range(5)]
        instances = []
        with generated_library(frames) as (lib, assets, sources):
            snapshot = [fingerprint(p) for p in sources+[Path(a['path']) for a in assets]]
            with patch('people_mask.PersonMasker', generated_masker(instances)), \
                 patch('native_alignment.estimate_detail_alignment', side_effect=AssertionError('None invoked native')), \
                 patch('detail_fusion.DetailRegion', side_effect=AssertionError('None allocated detail')):
                job = self.render(Composer(lib), self.params(assets, detail_roi=None))
            self.assertEqual(job['status'], 'done', job['error'])
            recipe = json.loads(Path(job['output']).with_suffix('.json').read_text())
            self.assertNotIn('static_detail_region', recipe['fusion_report'])
            self.assertEqual(snapshot, [fingerprint(p) for p in sources+[Path(a['path']) for a in assets]])
            self.assertEqual(instances[0].calls, 5)

    def test_api_invalid_combinations_never_create_jobs(self):
        base = texture(460931, (320, 480))
        frames = [cv2.warpAffine(base, np.float64([[1, 0, i*.5], [0, 1, i*.2]]), (480, 320)) for i in range(5)]
        with generated_library(frames) as (lib, assets, sources):
            composer = Composer(lib); initial = self.params(assets, detail_roi=[.2, .2, .6, .6])
            settings = lib.config_path.read_bytes()
            for change in ({'align': False}, {'fusion': 'smooth'}, {'remove_people': False},
                           {'preserve_motion': False}, {'shadow_cleanup': True},
                           {'protect_roi': [.1, .1, .3, .3]}, {'clean_roi': [.1, .1, .3, .3]},
                           {'detail_roi': [0, 0, .8, .8]}, {'detail_roi': [False, .2, .6, .6]},
                           {'detail_roi': [float('nan'), .2, .6, .6]}, {'detail_roi': [.2, .2, .1, .6]}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    composer.submit(dict(initial, **change))
            self.assertEqual(lib.rows('SELECT * FROM jobs'), [])
            self.assertFalse(composer.busy.locked())
            self.assertEqual(settings, lib.config_path.read_bytes())

    def test_composer_errors_close_detail_and_changed_source_sha_rejects(self):
        base = texture(460937, (320, 480))
        frames = [cv2.warpAffine(base, np.float64([[1, 0, i*.5], [0, 1, i*.2]]), (480, 320)) for i in range(5)]
        for fault in ('local_exception', 'unread_source_changed'):
            with self.subTest(fault=fault), generated_library(frames) as (lib, assets, sources):
                instances, details = [], []
                original_detail = DetailRegion
                class CapturedDetail(original_detail):
                    def __init__(self, *args, **kwargs):
                        super().__init__(*args, **kwargs); details.append(self)
                def damage_only_generated_archive(model):
                    if fault == 'unread_source_changed' and model.calls == 1:
                        Path(assets[1]['path']).write_bytes(b'changed isolated generated archive before load')
                source_snapshot = [fingerprint(p) for p in sources]
                with patch('people_mask.PersonMasker', generated_masker(instances, damage_only_generated_archive)), \
                     patch('detail_fusion.DetailRegion', CapturedDetail), \
                     patch('native_alignment.estimate_detail_alignment', side_effect=ValueError('generated local estimator fault')):
                    composer = Composer(lib)
                    job = self.render(composer, self.params(assets, detail_roi=[.2, .2, .6, .6]))
                self.assertEqual(job['status'], 'error')
                self.assertIn('原片内容已变化' if fault == 'unread_source_changed' else 'generated local estimator fault', job['error'])
                self.assertEqual(source_snapshot, [fingerprint(p) for p in sources])
                self.assertTrue(instances[0].closed)
                self.assertIsNone(details[0].acc); self.assertIsNone(details[0].count)
                self.assertFalse(list((lib.root/'exports').iterdir()))
                self.assertFalse(composer.busy.locked())


if __name__ == '__main__':
    unittest.main()
