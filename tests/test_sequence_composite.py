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
        self.assertLess(self.single_report['contested_fraction'], .005)
        self.assertEqual([len(found) for found in self.single.regions], [1] * 24)

    def test_border_that_alignment_left_unfilled_does_not_become_foreground(self):
        # A sub-pixel shift leaves the last column and the first row unfilled (zero, not valid) in later frames.
        frames, scene = self.frames['single'], self.scene['single']
        border = np.zeros(SIZE, bool)
        border[0], border[:, -1] = True, True
        with tempfile.TemporaryDirectory() as scratch:
            analysis = engine.SequenceAnalysis(scratch, len(frames), SIZE + (3,))
            for index, frame in enumerate(frames):
                valid = ~border if index >= 8 else EVERYWHERE
                analysis.add(index, np.where(valid[..., None], frame, 0).astype(np.float32), valid)
            analysis.finish()
        beside = cv2.dilate(border.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
        for mask, label in zip(analysis.masks, scene['labels']):
            subject = cv2.dilate((label == synthetic.MAIN).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
            self.assertFalse((mask & beside & ~subject).any())
        self.assertEqual([len(found) for found in analysis.regions], [1] * 24)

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

    def test_foliage_that_never_holds_still_is_not_foreground(self):
        leaves = (slice(0, 72), slice(0, 84))
        analysis, _ = analyse(self.frames['busy'])
        self.assertEqual(sum(int(mask[leaves].sum()) for mask in analysis.masks), 0)
        factor, engine.FLICKER_FACTOR = engine.FLICKER_FACTOR, 0.
        try:
            naive, _ = analyse(self.frames['busy'])
        finally:
            engine.FLICKER_FACTOR = factor
        self.assertGreater(sum(mask[leaves].any() for mask in naive.masks), 12)

    def test_subject_that_stands_for_most_of_the_burst_is_still_seen_against_an_empty_scene(self):
        frames = self.frames['inplace']
        with tempfile.TemporaryDirectory() as scratch:
            analysis = engine.SequenceAnalysis(scratch, len(frames), SIZE + (3,))
            for index, frame in enumerate(frames):
                analysis.add(index, frame, EVERYWHERE)
            analysis.add_empty(linear(self.scene['inplace']['clean']), EVERYWHERE)
            report = analysis.finish()
        self.assertTrue(analysis.empty_used and report['empty_scene']['used'])
        for mask, label in zip(analysis.masks, self.scene['inplace']['labels']):
            truth = label == synthetic.MAIN
            self.assertGreaterEqual((mask & truth).sum() / truth.sum(), .98)
        # Without the empty scene the standing subject is the plate, so the standing frames show nothing.
        alone, _ = analyse(frames)
        self.assertFalse(alone.empty_used)
        self.assertEqual(int(alone.masks[0].sum()), 0)

    def test_empty_scene_with_another_exposure_is_matched_and_a_wrong_one_is_reported(self):
        frames, clean = self.frames['single'], linear(self.scene['single']['clean'])
        for scale, used in ((.8, True), (.02, False)):
            with tempfile.TemporaryDirectory() as scratch:
                analysis = engine.SequenceAnalysis(scratch, len(frames), SIZE + (3,))
                for index, frame in enumerate(frames):
                    analysis.add(index, frame, EVERYWHERE)
                analysis.add_empty(clean * scale, EVERYWHERE)
                report = analysis.finish()
            self.assertEqual((analysis.empty_used, report['empty_scene']['used']), (used, used), scale)
            self.assertEqual(analysis.warnings, [] if used else ['empty_unusable'])
            self.assertLess(codes_apart(analysis.plate, clean, EVERYWHERE), 4)

    def test_regions_measure_shadow_and_edge(self):
        analysis, _ = analyse(self.frames['shadow'])
        found = sorted(analysis.regions[12], key=lambda region: -region['area'])
        self.assertEqual(len(found), 2)
        self.assertLess(found[0]['shadow'], .1)
        self.assertGreater(found[1]['shadow'], .6)
        self.assertFalse(found[0]['edge'] or found[1]['edge'])
        self.assertTrue(np.array_equal(analysis.labels[12] > 0, analysis.masks[12]))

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
        self.assertGreater(len(chosen), 5)
        self.assertLessEqual(engine.crowding(self.single.masks, chosen), engine.OVERLAP_CROWDED)

    def test_requested_number_comes_before_keeping_moments_apart(self):
        masks = []
        for x in range(0, 80, 5):       # 20 wide, 75 of travel: four fit side by side, five have to overlap a little
            mask = np.zeros((60, 140), bool)
            mask[20:40, 10 + x:30 + x] = True
            masks.append(mask)
        four, five = engine.pick_frames(masks, 4), engine.pick_frames(masks, 5)
        self.assertEqual((len(four), len(five)), (4, 5))
        self.assertLessEqual(engine.crowding(masks, four), engine.OVERLAP_MAX)
        self.assertGreater(engine.crowding(masks, five), engine.OVERLAP_MAX)
        self.assertLessEqual(engine.crowding(masks, five), engine.OVERLAP_CROWDED)
        many = engine.pick_frames(masks, 12)                           # more than a few would cover each other
        self.assertTrue(5 <= len(many) < 12)
        self.assertLessEqual(engine.crowding(masks, many), engine.OVERLAP_CROWDED)

    def test_one_frame_jump_of_the_mask_centre_does_not_bend_the_spacing(self):
        masks = [mask.copy() for mask in self.single.masks]
        masks[3][5:60, 300:380] = True          # for one frame something far away joins the mask
        chosen, undisturbed = engine.pick_frames(masks, 5), engine.pick_frames(self.single.masks, 5)
        self.assertLessEqual(max(abs(a - b) for a, b in zip(chosen, undisturbed)), 1)

    def test_moments_cut_by_the_picture_edge_are_skipped(self):
        masks = []
        for x in range(-10, 150, 10):
            mask = np.zeros((60, 140), bool)
            mask[20:40, max(0, x):max(0, x + 20)] = True
            masks.append(mask)
        chosen = engine.pick_frames(masks, 4)
        self.assertTrue(all(not engine.touches_border(masks[i]) for i in chosen))

    def test_path_that_comes_back_does_not_put_two_moments_on_one_spot(self):
        masks = []
        for x in (10, 40, 70, 100, 70, 40, 10):
            mask = np.zeros((60, 140), bool)
            mask[20:40, x:x + 20] = True
            masks.append(mask)
        chosen = engine.pick_frames(masks, 7)
        self.assertEqual(len(chosen), 4)
        self.assertLessEqual(engine.crowding(masks, chosen), engine.OVERLAP_MAX)

    def test_moment_whose_pasted_layer_would_hide_another_is_not_chosen_with_it(self):
        bodies, covers = [], []
        for x in (40, 70, 100):
            body, cover = np.zeros((60, 140), bool), np.zeros((60, 140), bool)
            body[20:40, x:x + 20] = True
            cover[20:40, x - 30:x + 20] = True      # what is laid with it reaches back over the one before
            bodies.append(body)
            covers.append(cover)
        self.assertEqual(engine.pick_frames(bodies, 3), [0, 1, 2])
        self.assertEqual(engine.pick_frames(bodies, 3, covers), [0, 2])
        self.assertEqual(engine.crowding(bodies, [0, 1], covers), 1.)
        self.assertEqual(engine.crowding(bodies, [0, 2], covers), 0.)

    def test_moments_the_edge_cuts_deeply_are_left_out_before_ones_it_only_grazes(self):
        masks = []
        for x, top in ((0, 0), (30, 0), (60, 0), (90, 15)):
            mask = np.zeros((60, 140), bool)
            mask[top:top + 20, x:x + 20] = True
            masks.append(mask)
        masks[1][0, 30:48] = masks[2][0, 60:78] = False      # these two only graze the top edge
        self.assertAlmostEqual(engine.edge_contact(masks[0]), 39 / 20)
        self.assertLessEqual(engine.edge_contact(masks[1]), engine.EDGE_CUT)
        self.assertEqual(engine.edge_contact(masks[3]), 0)
        self.assertEqual(engine.pick_frames(masks, 4), [1, 2, 3])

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

    def test_shadow_of_a_later_moment_lies_beneath_an_earlier_subject(self):
        labels, frames = self.scene['single']['labels'], self.frames['single']
        body = core(labels[10] == synthetic.MAIN, 3) & ~cv2.dilate(self.single.masks[11].astype(np.uint8),
                                                                   np.ones((7, 7), np.uint8)).astype(bool)
        chosen = {10: self.single.masks[10], 11: self.single.masks[11] | body}      # as if 11's shadow fell on 10
        flat, _, _ = render(frames, self.single, chosen)
        layered, _, _ = render(frames, self.single, chosen, shadows={11: body})
        inner = core(body, 1)
        self.assertGreater(inner.sum(), 30)
        self.assertLess(codes_apart(flat, frames[11], inner), 1)        # pasted on top, it hides the earlier subject
        self.assertLess(codes_apart(layered, frames[10], inner), 1)     # beneath, the earlier subject stays
        outside = core(labels[11] == synthetic.MAIN, 2)
        self.assertLess(codes_apart(layered, frames[11], outside), 1)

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
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name)
        cls.results, cls.rows = {}, {}
        for position, kind in enumerate(synthetic.KINDS):
            synthetic.write(root / 'src', kind, synthetic.make(kind, seed=position))
            cls.results[kind] = run_engine.compose(root / 'src' / kind, root / 'run' / kind)
            again = run_engine.compose(root / 'src' / kind, root / 'again' / kind)
            assert cls.results[kind]['status'] == again['status']
            cls.rows[kind] = evaluate.score(root / 'src' / kind, root / 'run' / kind, root / 'again' / kind)
        cls.results['inplace+empty'] = run_engine.compose(root / 'src' / 'inplace', root / 'empty', empty=True)
        cls.rows['inplace+empty'] = evaluate.score(root / 'src' / 'inplace', root / 'empty')
        cls.root = root

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_engine_passes_every_automatic_gate_on_the_scenes_it_should(self):
        for kind in ('single', 'shadow', 'passerby', 'busy'):
            self.assertTrue(all(self.rows[kind]['pass'].values()), (kind, self.rows[kind]['pass']))
            self.assertEqual(len(self.rows[kind]['pass']), 8)
            self.assertEqual(self.results[kind]['warnings'], [])

    def test_other_movers_are_listed_but_not_kept(self):
        for kind in ('passerby', 'busy'):
            subjects = self.results[kind]['subjects']
            self.assertEqual([(s['id'], s['default'], s['kept']) for s in subjects], [(1, True, True), (2, False, False)])
            self.assertEqual({i['subject'] for i in self.results[kind]['instances']}, {1})

    def test_crossing_movers_are_two_subjects_and_the_meeting_is_not_pasted(self):
        result, row = self.results['crossing'], self.rows['crossing']
        listed = result['report']['subjects']
        self.assertEqual(len(listed), 2)
        self.assertGreaterEqual(len(listed[0]['merged_frames']), 4)
        self.assertFalse({i['frame'] for i in result['instances']} & set(listed[0]['merged_frames']))
        self.assertTrue(all(row['pass'][gate] for gate in ('residual', 'seam', 'spacing', 'tracking', 'recall', 'deterministic')))
        # While the two touch they are one region; that labelled frame is a known, measured gap.
        self.assertFalse(row['pass']['identification'])
        self.assertEqual(row['identification']['unmerged_frames'], row['identification']['labelled_frames'] - 1)

    def test_refusals_say_why_and_keep_the_evidence(self):
        pan, inplace = self.results['pan'], self.results['inplace']
        self.assertEqual((pan['status'], pan['code'], self.rows['pan']['pass']['failure_visible']), ('refused', 'camera_moving', True))
        # A jump on the spot without an empty scene: the plate holds the standing subject, and that is said.
        self.assertEqual((inplace['status'], inplace['warnings']), ('refused', ['plate_holes']))
        self.assertTrue(self.rows['inplace']['pass']['failure_visible'])
        self.assertIn('空场', inplace['message'])
        self.assertIn('analysis', inplace['report'])
        self.assertEqual(len(inplace['report']['subjects']), 1)
        self.assertGreater(inplace['seconds']['analyse'], 0)

    def test_empty_scene_makes_the_jump_on_the_spot_possible(self):
        result, row = self.results['inplace+empty'], self.rows['inplace+empty']
        self.assertEqual((result['status'], result['warnings']), ('done', []))
        self.assertEqual(len(result['instances']), 2)
        self.assertTrue(all(row['pass'][gate] for gate in ('residual', 'seam', 'identification', 'tracking', 'recall')))

    def test_options_reach_the_bundle(self):
        source = self.root / 'src' / 'passerby'
        both = run_engine.compose(source, self.root / 'both', keep=(1, 2))
        self.assertEqual([s['kept'] for s in both['subjects']], [True, True])
        other = run_engine.compose(source, self.root / 'other', keep=(2,))
        self.assertEqual(({i['subject'] for i in other['instances']}, other['subjects'][0]['kept']), ({2}, False))
        missing = run_engine.compose(source, self.root / 'missing', keep=(7,))
        self.assertEqual((missing['status'], missing['code']), ('refused', 'error'))
        no_empty = run_engine.compose(self.root / 'src' / 'single', self.root / 'bare', empty=True)
        self.assertEqual(no_empty['status'], 'done')


if __name__ == '__main__':
    unittest.main()
