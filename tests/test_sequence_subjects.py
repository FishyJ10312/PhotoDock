"""Telling the movers of a time composite apart, on generated truth.

Drawn scenes prove the rules (what is one subject, what travels with it, what
is only flicker or a ghost); they say nothing about real photographs.
"""
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'qa' / 'v0700-sequence')]
import seqmetrics
import sequence_composite as engine
import synthetic
from imaging import linear
from sequence_subjects import Subjects

SIZE = (240, 384)
EVERYWHERE = np.ones(SIZE, bool)


def analyse(frames, empty=None):
    with tempfile.TemporaryDirectory() as scratch:
        analysis = engine.SequenceAnalysis(scratch, len(frames), SIZE + (3,))
        for index, frame in enumerate(frames):
            analysis.add(index, frame, EVERYWHERE)
        if empty is not None:
            analysis.add_empty(empty, EVERYWHERE)
        analysis.finish()
    return analysis


def smear(mask):
    """The harness's fixed rough stroke, drawn as the brush would draw it."""
    points, radius = seqmetrics.simulated_stroke(mask)
    canvas = np.zeros(SIZE, np.uint8)
    pixels = np.round(np.array(points) * (SIZE[1], SIZE[0])).astype(np.int32)
    cv2.polylines(canvas, [pixels], False, 1, max(1, round(2 * radius * max(SIZE))))
    return canvas.astype(bool)


class Scenes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scene = {kind: synthetic.make(kind, seed=position) for position, kind in enumerate(synthetic.KINDS)
                     if kind != 'pan'}
        cls.frames = {kind: [linear(frame) for frame in scene['frames']] for kind, scene in cls.scene.items()}
        cls.analysis = {kind: analyse(frames) for kind, frames in cls.frames.items()}
        cls.subjects = {kind: Subjects(analysis) for kind, analysis in cls.analysis.items()}

    def share(self, kind, sid, frame, value, **options):
        truth = self.scene[kind]['labels'][frame] == value
        mask = self.subjects[kind].mask(sid, frame, **options)
        return 0. if mask is None else float((mask & truth).sum()) / truth.sum()


class SubjectTests(Scenes):
    def test_one_mover_is_one_subject_through_the_whole_burst(self):
        listed = self.subjects['single'].listing()
        self.assertEqual([(s['id'], s['default'], s['frames'], s['merged_frames']) for s in listed],
                         [(1, True, list(range(24)), [])])
        for frame in range(24):
            self.assertGreaterEqual(self.share('single', 1, frame, synthetic.MAIN), .98)
        self.assertEqual(self.subjects['single'].warnings(1), [])

    def test_second_mover_is_its_own_subject_and_the_athlete_is_preselected(self):
        subjects = self.subjects['passerby']
        self.assertEqual(len(subjects.groups), 2)
        for frame in range(24):
            self.assertGreaterEqual(self.share('passerby', 1, frame, synthetic.MAIN), .98)
            self.assertEqual(self.share('passerby', 1, frame, synthetic.OTHER), 0)
            self.assertGreaterEqual(self.share('passerby', 2, frame, synthetic.OTHER), .98)
        together = subjects.masks([1, 2])
        self.assertTrue(np.array_equal(together[5], subjects.mask(1, 5) | subjects.mask(2, 5)))

    def test_person_model_moves_a_person_ahead_of_a_bigger_mover(self):
        people = [label == synthetic.OTHER for label in self.scene['passerby']['labels']]
        subjects = Subjects(self.analysis['passerby'], people)
        self.assertGreaterEqual(self.share('passerby', 2, 5, synthetic.OTHER), .98)      # without the model
        mask = subjects.mask(1, 5)
        self.assertGreaterEqual(float((mask & people[5]).sum()) / people[5].sum(), .98)
        self.assertGreater(subjects.listing()[0]['person_share'], .6)
        self.assertLess(subjects.listing()[1]['person_share'], .01)

    def test_shadow_travels_with_its_subject_and_can_be_left_out(self):
        subjects = self.subjects['shadow']
        self.assertEqual([(s['parts'], s['shadow_parts']) for s in subjects.listing()], [(1, 1)])
        shade = self.scene['shadow']['labels'][12] == synthetic.IGNORE
        with_shadow, without = subjects.mask(1, 12), subjects.mask(1, 12, shadows=False)
        self.assertGreaterEqual((with_shadow & shade).sum() / shade.sum(), .95)
        self.assertEqual(int((without & shade).sum()), 0)
        self.assertGreaterEqual(self.share('shadow', 1, 12, synthetic.MAIN, shadows=False), .98)

    def test_sunlit_shadow_turned_blue_by_the_sky_still_follows_its_subject(self):
        frames, shades = [], []
        floor = round(SIZE[0] * .78)
        for frame, label in zip(self.frames['single'], self.scene['single']['labels']):
            xs = np.nonzero(label == synthetic.MAIN)[1]
            shade = np.zeros(SIZE, np.uint8)
            cv2.ellipse(shade, (round(xs.mean()), floor + 6), (22, 4), 0, 0, 360, 1, -1)
            frame = frame.copy()
            frame[shade > 0] *= np.array([.17, .2, .29], np.float32)     # sunlight gone, blue sky left
            frames.append(frame)
            shades.append(shade > 0)
        subjects = Subjects(analyse(frames))
        self.assertEqual([(s['parts'], s['shadow_parts']) for s in subjects.listing()], [(1, 1)])
        # Mid-jump the subject is far above its shadow; the moment still carries it.
        self.assertGreaterEqual((subjects.mask(1, 12) & shades[12]).sum() / shades[12].sum(), .95)
        self.assertEqual(int((subjects.mask(1, 12, shadows=False) & shades[12]).sum()), 0)

    def test_long_shadow_touching_the_subject_is_cut_away_from_it_and_the_subject_is_kept(self):
        # Low sun: the shadow runs from the feet along the ground. Next to the subject a shadow cannot be told
        # from a dark part of it (a tyre, a black helmet) by colour, so only its far part is cut.
        frames, labels = [], []
        for frame, label in zip(self.scene['single']['frames'], self.scene['single']['labels']):
            ys, xs = np.nonzero(label == synthetic.MAIN)
            shade = np.zeros(SIZE, bool)
            shade[ys.max() + 1:ys.max() + 13, max(0, xs.min() - 70):xs.max() + 7] = True
            image = frame.astype(np.float32)
            image[shade] *= .6
            frames.append(linear(image.round().astype(np.uint8)))
            labels.append(shade)
        subjects = Subjects(analyse(frames))
        self.assertEqual(subjects.listing()[0]['parts'], 0)      # one connected region, not a separate part
        kept, cut = subjects.mask(1, 12), subjects.mask(1, 12, shadows=False)
        self.assertGreaterEqual((kept & labels[12]).sum() / labels[12].sum(), .95)
        truth = self.scene['single']['labels'][12] == synthetic.MAIN
        far = labels[12].copy()
        far[:, np.nonzero(truth)[1].min() - 35:] = False
        self.assertLessEqual((cut & far).sum() / far.sum(), .15)
        self.assertGreaterEqual((cut & truth).sum() / truth.sum(), .97)

    def test_flicker_and_blinking_lights_are_not_subjects(self):
        subjects = self.subjects['busy']
        self.assertEqual(len(subjects.groups), 2)
        self.assertGreaterEqual(self.share('busy', 1, 12, synthetic.MAIN), .98)
        self.assertGreaterEqual(self.share('busy', 2, 12, synthetic.OTHER), .9)
        self.assertEqual(subjects.listing()[0]['shadow_parts'], 1)
        self.assertTrue(any(len(track['frames']) >= 6 for track in subjects.stills))     # the lamp, seen and set aside
        self.assertEqual(subjects.warnings(1), [])

    def test_movers_that_meet_stay_two_subjects_and_the_meeting_is_marked(self):
        subjects = self.subjects['crossing']
        listed = subjects.listing()
        self.assertEqual(len(listed), 2)
        self.assertEqual(listed[0]['merged_frames'], [11, 12, 13, 14, 15, 16])
        moments = subjects.moments([1])
        self.assertTrue(all(moments[frame] is None for frame in listed[0]['merged_frames']))
        self.assertIsNotNone(moments[10])
        for frame in (5, 20):
            self.assertEqual(self.share('crossing', 1, frame, synthetic.OTHER), 0)
            self.assertGreaterEqual(self.share('crossing', 2, frame, synthetic.OTHER), .98)

    def test_track_survives_frames_in_which_the_subject_is_not_found(self):
        analysis = analyse(self.frames['single'])
        for frame in (9, 10):
            analysis.regions[frame] = []
        subjects = Subjects(analysis)
        self.assertEqual(len(subjects.groups), 1)
        self.assertEqual(subjects.listing()[0]['frames'], [f for f in range(24) if f not in (9, 10)])
        self.assertIsNone(subjects.mask(1, 9))
        for frame in (9, 10, 11, 12, 13):       # longer than a gap, short enough to stitch
            analysis.regions[frame] = []
        self.assertEqual(len(Subjects(analysis).groups), 1)

    def test_listing_is_repeatable(self):
        again = Subjects(analyse(self.frames['busy']))
        self.assertEqual(again.listing(), self.subjects['busy'].listing())


class WarningTests(Scenes):
    def test_jump_on_the_spot_is_flagged_and_its_ghost_frames_are_not_offered(self):
        subjects = self.subjects['inplace']
        self.assertEqual(subjects.warnings(1), ['plate_holes'])
        with self.assertRaises(engine.SequenceRefused) as refusal:
            engine.pick_frames(subjects.moments([1]), 5)
        self.assertEqual(refusal.exception.code, 'little_motion')
        self.assertIn('空场', str(refusal.exception))

    def test_empty_scene_removes_the_warning_and_shows_the_whole_jump(self):
        subjects = Subjects(analyse(self.frames['inplace'], linear(self.scene['inplace']['clean'])))
        listed = subjects.listing()
        self.assertEqual([(s['frames'], s['merged_frames']) for s in listed], [(list(range(24)), [])])
        self.assertEqual(subjects.warnings(1), [])
        chosen = engine.pick_frames(subjects.moments([1]), 5)
        self.assertEqual(len(chosen), 2)        # on the ground and in the air; more would overlap

    def test_subject_that_only_appears_mid_burst_is_not_flagged_when_nothing_stays_behind(self):
        frames = list(self.frames['single'])
        clean = linear(self.scene['single']['clean'])
        for frame in range(8):
            frames[frame] = clean
        subjects = Subjects(analyse(frames))
        self.assertEqual(subjects.listing()[0]['frames'][0], 8)
        self.assertEqual(subjects.warnings(1), [])

    def test_nothing_that_travels_is_refused_with_advice(self):
        rng = np.random.default_rng(5)
        frames = []
        for index in range(12):
            image = self.scene['single']['clean'].astype(np.float32) + rng.normal(0, 2, SIZE + (3,))
            if index // 3 % 2:
                image[100:130, 200:230] = (250, 240, 200)
            frames.append(linear(np.clip(image, 0, 255).round().astype(np.uint8)))
        subjects = Subjects(analyse(frames))
        self.assertEqual(subjects.groups, {})
        self.assertEqual(subjects.warnings(), ['plate_holes'])
        with self.assertRaises(engine.SequenceRefused) as refusal:
            subjects.require()
        self.assertEqual(refusal.exception.code, 'no_subject')
        self.assertIn('涂抹', str(refusal.exception))


class StrokeTests(Scenes):
    def test_smear_on_a_listed_subject_names_it(self):
        subjects = Subjects(self.analysis['passerby'])
        other = self.scene['passerby']['labels'][7] == synthetic.OTHER
        self.assertEqual(subjects.from_stroke(7, smear(other)), 2)
        self.assertEqual(subjects.from_stroke(7, smear(self.scene['passerby']['labels'][7] == synthetic.MAIN)), 1)
        self.assertEqual(len(subjects.groups), 2)

    def test_smear_on_something_that_is_not_listed_adds_it(self):
        subjects = Subjects(self.analysis['busy'])
        lamp = np.zeros(SIZE, bool)
        lamp[120:128, 370:378] = True
        lit = next(frame for frame in range(24) if (self.analysis['busy'].masks[frame] & lamp).any())
        sid = subjects.from_stroke(lit, smear(lamp))
        self.assertEqual(sid, 3)
        mask = subjects.mask(sid, lit)
        self.assertGreaterEqual((mask & lamp).sum() / lamp.sum(), .9)
        self.assertLess(mask.sum(), 4 * lamp.sum())
        self.assertFalse(subjects.listing()[2]['default'])

    def test_smear_on_plain_background_or_an_unused_frame_is_refused(self):
        subjects = Subjects(self.analysis['single'])
        corner = np.zeros(SIZE, bool)
        corner[5:15, 5:60] = True
        with self.assertRaises(engine.SequenceRefused) as refusal:
            subjects.from_stroke(3, corner)
        self.assertEqual(refusal.exception.code, 'stroke_empty')
        with self.assertRaises(ValueError):
            subjects.from_stroke(99, corner)


if __name__ == '__main__':
    unittest.main()
