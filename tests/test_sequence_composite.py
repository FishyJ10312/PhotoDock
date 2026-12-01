"""Time-composite engine on generated truth: plate, foreground, frame choice, layering.

Drawn scenes prove the mechanics (what is excluded, what is pasted, in which
order, what is refused); they say nothing about quality on real photographs.
"""
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'qa' / 'v0700-sequence')]
import evaluate
import run_engine
import sequence_composite as engine
import synthetic
from deghost import display_codes
from imaging import linear

SIZE = (240, 384)
EVERYWHERE = np.ones(SIZE, bool)


def analyse(frames, shape=SIZE):
    with tempfile.TemporaryDirectory() as scratch:
        analysis = engine.SequenceAnalysis(scratch, len(frames), shape + (3,))
        for index, frame in enumerate(frames):
            analysis.add(index, frame, np.ones(shape, bool))
        return analysis, analysis.finish()


def render(frames, analysis, chosen, **options):
    shape = frames[0].shape
    job = engine.SequenceRender(shape, analysis.masks, chosen, analysis.plate, gains=analysis.gains, **options)
    for index, frame in enumerate(frames):
        job.add(index, frame, np.ones(shape[:2], bool))
    return job.finish()


def codes_apart(a, b, where):
    return float(np.abs(display_codes(a) - display_codes(b)).max(axis=-1)[where].max())


def core(mask, pixels=3):
    return cv2.erode(mask.astype(np.uint8), np.ones((2 * pixels + 1,) * 2, np.uint8)).astype(bool)


class Scenes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scene = {kind: synthetic.make(kind, seed=position) for position, kind in enumerate(synthetic.KINDS)}
        cls.frames = {kind: [linear(frame) for frame in scene['frames']] for kind, scene in cls.scene.items()}
        cls.single, cls.single_report = analyse(cls.frames['single'])
        cls.passerby, _ = analyse(cls.frames['passerby'])


class AnalysisTests(Scenes):
    def test_foreground_covers_the_subject_without_ballooning(self):
        for mask, label in zip(self.single.masks, self.scene['single']['labels']):
            truth = label == synthetic.MAIN
            self.assertGreaterEqual((mask & truth).sum() / truth.sum(), .98)
            self.assertGreaterEqual((mask & truth).sum() / mask.sum(), .7)
        self.assertEqual(self.single_report['warnings'], [])
        self.assertEqual(self.single_report['frames_used'], 24)
        self.assertLess(self.single_report['contested_fraction'], engine.PLATE_HOLE_LIMIT)

    def test_plate_is_the_empty_scene(self):
        self.assertLess(codes_apart(self.single.plate, linear(self.scene['single']['clean']), EVERYWHERE), 4)

    def test_flicker_is_matched_instead_of_read_as_foreground(self):
        frames = [frame * (1.1 if index % 2 else .9) for index, frame in enumerate(self.frames['single'])]
        analysis, report = analyse(frames)
        for mask, label in zip(analysis.masks, self.scene['single']['labels']):
            truth = label == synthetic.MAIN
            self.assertGreaterEqual((mask & truth).sum() / truth.sum(), .98)
            self.assertLess(mask.mean(), .03)
        self.assertGreater(max(abs(f['exposure_ev']) for f in report['frames']), .1)

    def test_frame_outside_the_exposure_range_is_left_out_and_reported(self):
        frames = list(self.frames['single'])
        frames[5] = np.clip(frames[5] * 3, 0, 1)
        analysis, report = analyse(frames)
        self.assertIsNone(analysis.masks[5])
        self.assertEqual((report['frames_used'], report['frames'][5]['used']), (23, False))
        self.assertIn('曝光', report['frames'][5]['reason'])
        chosen = [i for i in engine.pick_frames(analysis.masks, 5)]
        self.assertNotIn(5, chosen)
        output, _, _ = render(frames, analysis, {i: analysis.masks[i] for i in chosen})
        self.assertTrue(np.isfinite(output).all())

    def test_panning_camera_is_refused(self):
        with self.assertRaises(engine.SequenceRefused) as refusal:
            analyse(self.frames['pan'])
        self.assertEqual(refusal.exception.code, 'camera_moving')
        self.assertIn('固定机位', str(refusal.exception))

    def test_jump_on_the_spot_warns_about_the_plate_then_refuses(self):
        analysis, report = analyse(self.frames['inplace'])
        self.assertEqual(report['warnings'], ['plate_holes'])
        self.assertGreater(report['contested_fraction'], engine.PLATE_HOLE_LIMIT)
        with self.assertRaises(engine.SequenceRefused) as refusal:
            engine.pick_frames(analysis.masks, 5)
        self.assertEqual(refusal.exception.code, 'little_motion')

    def test_scene_without_a_mover_is_refused(self):
        rng = np.random.default_rng(3)
        still = [linear(np.clip(self.scene['single']['clean'] + rng.normal(0, 2, SIZE + (3,)), 0, 255).round().astype(np.uint8))
                 for _ in range(8)]
        with self.assertRaises(engine.SequenceRefused) as refusal:
            analyse(still)
        self.assertEqual(refusal.exception.code, 'no_subject')

    def test_frame_count_and_shape_are_checked(self):
        with tempfile.TemporaryDirectory() as scratch:
            for count in (4, 61, True):
                with self.assertRaises(ValueError):
                    engine.SequenceAnalysis(scratch, count, SIZE + (3,))
            analysis = engine.SequenceAnalysis(scratch, 5, SIZE + (3,))
            with self.assertRaises(ValueError):
                analysis.add(0, np.zeros((10, 10, 3), np.float32), np.ones((10, 10), bool))
            analysis.close()


class PickTests(Scenes):
    def test_moments_are_evenly_spaced_and_do_not_overlap(self):
        chosen = engine.pick_frames(self.single.masks, 5)
        self.assertEqual(len(chosen), 5)
        centres = np.array([engine.centroid(self.single.masks[i]) for i in chosen])
        steps = np.linalg.norm(np.diff(centres, axis=0), axis=1)
        self.assertLess(steps.std() / steps.mean(), .25)
        for a, b in zip(chosen, chosen[1:]):
            self.assertLessEqual(engine.overlap(self.single.masks[a], self.single.masks[b]), engine.OVERLAP_MAX)

    def test_fewer_moments_when_the_requested_number_would_overlap(self):
        chosen = engine.pick_frames(self.single.masks, 24)
        self.assertLess(len(chosen), 24)
        self.assertGreaterEqual(len(chosen), 5)
        for a, b in zip(chosen, chosen[1:]):
            self.assertLessEqual(engine.overlap(self.single.masks[a], self.single.masks[b]), engine.OVERLAP_MAX)

    def test_moments_cut_by_the_picture_edge_are_skipped(self):
        masks = []
        for x in range(-10, 150, 10):
            mask = np.zeros((60, 140), bool)
            mask[20:40, max(0, x):max(0, x + 20)] = True
            masks.append(mask)
        chosen = engine.pick_frames(masks, 4)
        self.assertTrue(all(not engine.touches_border(masks[i]) for i in chosen))

    def test_count_is_validated(self):
        for count in (1, 61, 2.5, None):
            with self.assertRaises(ValueError):
                engine.pick_frames(self.single.masks, count)


class RenderTests(Scenes):
    def test_background_is_clean_and_moments_are_the_real_pixels(self):
        frames, labels = self.frames['single'], self.scene['single']['labels']
        chosen = engine.pick_frames(self.single.masks, 5)
        output, base, report = render(frames, self.single, {i: self.single.masks[i] for i in chosen})
        clean = linear(self.scene['single']['clean'])
        self.assertLess(codes_apart(base, clean, EVERYWHERE), 3)
        pasted = np.zeros(SIZE, bool)
        for index in chosen:
            subject = core(labels[index] == synthetic.MAIN)
            self.assertLess(codes_apart(output, frames[index], subject), 1, index)
            pasted |= cv2.dilate(self.single.masks[index].astype(np.uint8), np.ones((15, 15), np.uint8)).astype(bool)
        self.assertLess(codes_apart(output, clean, ~pasted), 3)
        self.assertEqual([i['frame'] for i in report['instances']], chosen)
        self.assertEqual((report['fallback_pixels'], report['inpainting']), (0, False))
        self.assertGreaterEqual(report['minimum_clear_samples'], 5)

    def test_mover_that_is_not_chosen_disappears(self):
        frames, labels = self.frames['passerby'], self.scene['passerby']['labels']
        mains = [mask & cv2.dilate((label == synthetic.MAIN).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
                 for mask, label in zip(self.passerby.masks, labels)]
        chosen = engine.pick_frames(mains, 5)
        output, _, _ = render(frames, self.passerby, {i: mains[i] for i in chosen})
        walked = np.any([label == synthetic.OTHER for label in labels], axis=0)
        self.assertGreater(walked.sum(), 1000)
        self.assertLess(codes_apart(output, linear(self.scene['passerby']['clean']), walked), 3)

    def test_overlapping_moments_follow_the_chosen_order(self):
        labels = self.scene['single']['labels']
        frames = list(self.frames['single'])
        frames[11] = frames[11].copy()
        frames[11][labels[11] == synthetic.MAIN] = (.8, .05, .05)     # tell the two neighbours apart
        pair = {10: self.single.masks[10], 11: self.single.masks[11]}
        shared = core(labels[10] == synthetic.MAIN, 2) & core(labels[11] == synthetic.MAIN, 2)
        self.assertGreater(shared.sum(), 50)
        later, _, _ = render(frames, self.single, pair)
        earlier, _, report = render(frames, self.single, pair, later_on_top=False)
        self.assertLess(codes_apart(later, frames[11], shared), 1)
        self.assertLess(codes_apart(earlier, frames[10], shared), 1)
        self.assertEqual(report['order'], 'earlier_on_top')

    def test_output_can_be_larger_than_the_analysis(self):
        big = synthetic.make('single', seed=0, size=(480, 768))
        frames = [linear(frame) for frame in big['frames']]
        small = [cv2.resize(frame, (384, 240), interpolation=cv2.INTER_AREA) for frame in frames]
        analysis, _ = analyse(small)
        chosen = engine.pick_frames(analysis.masks, 5)
        output, base, _ = render(frames, analysis, {i: analysis.masks[i] for i in chosen})
        self.assertEqual(output.shape, (480, 768, 3))
        self.assertLess(codes_apart(base, linear(big['clean']), np.ones((480, 768), bool)), 3)
        for index in chosen:
            self.assertLess(codes_apart(output, frames[index], core(big['labels'][index] == synthetic.MAIN, 5)), 1, index)

    def test_never_clear_pixels_fall_back_to_the_plate(self):
        blocked = np.zeros(SIZE, bool)
        blocked[5:15, 5:15] = True
        analysis, _ = analyse(self.frames['single'])
        analysis.masks = [mask | blocked for mask in analysis.masks]
        output, base, report = render(self.frames['single'], analysis, {12: self.single.masks[12]})
        self.assertGreaterEqual(report['fallback_pixels'], 100)
        self.assertLess(codes_apart(base, analysis.plate, blocked), .01)

    def test_misuse_is_rejected(self):
        masks = self.single.masks
        with self.assertRaises(ValueError):
            engine.SequenceRender(SIZE + (3,), masks, {}, self.single.plate)
        with self.assertRaises(ValueError):
            engine.SequenceRender(SIZE + (3,), masks, {99: masks[0]}, self.single.plate)
        job = engine.SequenceRender(SIZE + (3,), masks, {3: masks[3]}, self.single.plate)
        with self.assertRaises(ValueError):
            job.add(1, self.frames['single'][1], EVERYWHERE)
        with self.assertRaises(ValueError):
            job.finish()


class HarnessTests(unittest.TestCase):
    def test_engine_passes_the_harness_gates_it_is_meant_to(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            rows = {}
            for position, kind in enumerate(synthetic.KINDS):
                synthetic.write(root / 'src', kind, synthetic.make(kind, seed=position))
                result = run_engine.compose(root / 'src' / kind, root / 'run' / kind)
                again = run_engine.compose(root / 'src' / kind, root / 'again' / kind)
                self.assertEqual(result['status'], again['status'])
                rows[kind] = evaluate.score(root / 'src' / kind, root / 'run' / kind, root / 'again' / kind)
        for kind in ('single', 'shadow'):
            self.assertTrue(all(rows[kind]['pass'].values()), (kind, rows[kind]['pass']))
            self.assertEqual(len(rows[kind]['pass']), 8)
        # Refusing a pan and flagging a jump on the spot is the required behaviour.
        self.assertEqual((rows['pan']['status'], rows['pan']['pass']['failure_visible']), ('refused', True))
        self.assertEqual((rows['inplace']['warnings'], rows['inplace']['pass']['failure_visible']), (['plate_holes'], True))
        # Until subjects are told apart, a second mover is part of the one subject: a known, measured gap.
        for kind in ('passerby', 'crossing'):
            self.assertFalse(rows[kind]['pass']['identification'], kind)
            self.assertTrue(rows[kind]['pass']['residual'] and rows[kind]['pass']['deterministic'], kind)


if __name__ == '__main__':
    unittest.main()
