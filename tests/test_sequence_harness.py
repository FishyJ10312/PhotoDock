"""The time-composite QA harness measures what it says, on generated truth.

These tests pin the harness (qa/v0700-sequence), not the quality of any
compositor: the naive baseline is expected to pass easy scenes and to be
caught on panning, in-place and crossing subjects.
"""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'qa' / 'v0700-sequence'))
import baseline
import bundle
import evaluate
import extract_frames
import seqmetrics as m
import synthetic


def disc(shape, centre, radius):
    y, x = np.indices(shape)
    return (x - centre[0]) ** 2 + (y - centre[1]) ** 2 <= radius ** 2


class MetricTests(unittest.TestCase):
    def test_recall_and_precision_ignore_uncertain_pixels(self):
        label = np.zeros((10, 10), np.uint8)
        label[2:6, 2:6] = 1
        label[6:8, 2:6] = m.IGNORE
        predicted = np.zeros((10, 10), bool)
        predicted[2:8, 2:5] = True          # 12 of 16 true pixels, 6 on the ignored shadow
        recall, precision = m.recall_precision(predicted, label, 1)
        self.assertAlmostEqual(recall, .75)
        self.assertAlmostEqual(precision, 1.)

    def test_spacing_is_zero_for_even_steps_and_fails_uneven_ones(self):
        self.assertAlmostEqual(m.spacing_cv([(0, 0), (10, 0), (20, 0), (30, 0)]), 0.)
        self.assertGreater(m.spacing_cv([(0, 0), (2, 0), (20, 0), (22, 0)]), m.SPACING_CV_MAX)
        self.assertIsNone(m.spacing_cv([(0, 0), (10, 0)]))

    def test_adjacent_overlap_uses_the_smaller_instance(self):
        a, b = disc((40, 80), (20, 20), 10), disc((40, 80), (30, 20), 10)
        self.assertGreater(m.adjacent_overlap([a, b]), m.OVERLAP_MAX)
        self.assertEqual(m.adjacent_overlap([a, disc((40, 80), (60, 20), 10)]), 0.)

    def test_residual_finds_a_ghost_outside_the_kept_subject(self):
        base = np.full((60, 90, 3), 120, np.uint8)
        kept = disc((60, 90), (20, 30), 8)
        output = base.copy()
        output[kept] = 30
        self.assertEqual(m.residual(output, base, [kept]), 1.)
        output[40:50, 60:80] = 132           # a 12-code ghost of something not kept
        self.assertLess(m.residual(output, base, [kept]), m.RESIDUAL_MIN)

    def test_seam_rises_when_the_mask_cuts_through_the_subject(self):
        base = np.full((80, 120, 3), 120, np.uint8)
        whole = disc((80, 120), (60, 40), 20)
        source = base.copy()
        source[whole] = 20
        self.assertLess(m.seam(source, base, whole), 1.)
        half = whole.copy()
        half[:, 60:] = False
        self.assertGreater(m.seam(source, base, half), m.SEAM_LIMIT)

    def test_identify_reports_merges_and_switches(self):
        label = np.zeros((40, 80), np.uint8)
        label[disc((40, 80), (20, 20), 8)] = 1
        label[disc((40, 80), (60, 20), 8)] = 2
        apart = {7: label == 1, 9: label == 2}
        self.assertEqual(m.identify(label, 1, apart)[::2], (7, False))
        self.assertEqual(m.identify(label, 1, {7: label > 0})[::2], (7, True))
        self.assertFalse(m.switched(label, 1, apart[7]))
        self.assertTrue(m.switched(label, 1, apart[9]))

    def test_simulated_stroke_is_repeatable_and_stays_on_the_subject(self):
        mask = np.zeros((100, 200), bool)
        mask[40:60, 30:170] = True
        stroke, radius = m.simulated_stroke(mask)
        self.assertEqual((stroke, radius), m.simulated_stroke(mask))
        self.assertTrue(all(mask[round(y * 100), round(x * 200)] for x, y in stroke))
        self.assertLess(stroke[0][0], stroke[-1][0])
        self.assertTrue(.0005 <= radius <= .25)


class EndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        for position, kind in enumerate(synthetic.KINDS):
            synthetic.write(cls.root / 'src', kind, synthetic.make(kind, seed=position))
            baseline.compose(cls.root / 'src' / kind, cls.root / 'run' / kind)
        cls.rows = {kind: evaluate.score(cls.root / 'src' / kind, cls.root / 'run' / kind) for kind in synthetic.KINDS}

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_easy_scenes_pass_every_automatic_gate(self):
        for kind in ('single', 'passerby', 'shadow'):
            verdicts = self.rows[kind]['pass']
            self.assertEqual(set(verdicts), set(evaluate.GATES) - {'deterministic', 'usable'}, kind)
            self.assertTrue(all(verdicts.values()), (kind, verdicts))

    def test_unselected_mover_is_listed_but_absent_from_the_output(self):
        row = self.rows['passerby']
        self.assertEqual((row['subjects'], row['kept']), (2, [1]))
        self.assertEqual(row['residual']['reference'], 'empty_scene')
        self.assertGreaterEqual(row['residual']['clean_share'], m.RESIDUAL_MIN)

    def test_silent_output_on_a_panning_camera_is_caught(self):
        verdicts = self.rows['pan']['pass']
        self.assertFalse(verdicts['failure_visible'])
        self.assertFalse(verdicts['residual'])

    def test_missing_plate_hole_warning_is_caught(self):
        self.assertFalse(self.rows['inplace']['pass']['failure_visible'])

    def test_crossing_subjects_merged_into_one_are_caught(self):
        row = self.rows['crossing']
        self.assertFalse(row['pass']['identification'])
        self.assertLess(row['identification']['unmerged_frames'], row['identification']['labelled_frames'])

    def test_wrong_default_subject_fails_identification(self):
        target = self.root / 'wrong-default'
        shutil.copytree(self.root / 'run' / 'passerby', target)
        data = json.loads((target / 'result.json').read_text(encoding='utf-8'))
        for subject in data['subjects']:
            subject['default'] = subject['id'] == 2
        (target / 'result.json').write_text(json.dumps(data), encoding='utf-8')
        self.assertFalse(evaluate.score(self.root / 'src' / 'passerby', target)['pass']['identification'])

    def test_keeping_the_wrong_subject_counts_as_a_switch(self):
        target = self.root / 'wrong-kept'
        shutil.copytree(self.root / 'run' / 'passerby', target)
        data = json.loads((target / 'result.json').read_text(encoding='utf-8'))
        one, two = data['subjects']
        one['masks'], two['masks'] = two['masks'], one['masks']
        data['instances'] = [{'subject': 1, 'frame': int(frame)} for frame in list(one['masks'])[:3]]
        (target / 'result.json').write_text(json.dumps(data), encoding='utf-8')
        row = evaluate.score(self.root / 'src' / 'passerby', target)
        self.assertGreater(row['tracking']['switches'], 0)
        self.assertFalse(row['pass']['tracking'])

    def test_determinism_compares_output_bytes(self):
        again = self.root / 'again'
        baseline.compose(self.root / 'src' / 'single', again)
        same = evaluate.score(self.root / 'src' / 'single', self.root / 'run' / 'single', again)
        self.assertTrue(same['pass']['deterministic'])
        output = bundle.read_rgb(again / 'output.png')
        output[0, 0, 0] ^= 1
        bundle.write_image(again / 'output.png', output)
        changed = evaluate.score(self.root / 'src' / 'single', self.root / 'run' / 'single', again)
        self.assertFalse(changed['pass']['deterministic'])

    def test_refusal_needs_a_message_and_must_be_expected(self):
        target = self.root / 'refused'
        target.mkdir()
        body = {'version': 1, 'status': 'refused', 'message': '画面在移动，请使用三脚架。', 'frames': []}
        (target / 'result.json').write_text(json.dumps(body), encoding='utf-8')
        self.assertTrue(evaluate.score(self.root / 'src' / 'pan', target)['pass']['failure_visible'])
        self.assertFalse(evaluate.score(self.root / 'src' / 'single', target)['pass']['failure_visible'])
        body['message'] = ' '
        (target / 'result.json').write_text(json.dumps(body), encoding='utf-8')
        self.assertFalse(evaluate.score(self.root / 'src' / 'pan', target)['pass']['failure_visible'])

    def test_summary_applies_the_plan_gates_and_cli_writes_the_report(self):
        summary = evaluate.summarise(self.rows)
        self.assertEqual((summary['failure_visible']['passed'], summary['failure_visible']['evaluated']), (4, 6))
        self.assertFalse(summary['failure_visible']['gate_passed'])
        self.assertTrue(summary['spacing']['gate_passed'])
        report = self.root / 'report.json'
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            self.assertEqual(evaluate.main([str(self.root / 'src'), str(self.root / 'run'), str(report)]), 1)
        self.assertIn('| pan | done | ✗ |', printed.getvalue())
        self.assertEqual(set(json.loads(report.read_text(encoding='utf-8'))['sequences']), set(synthetic.KINDS))


class FormatTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def result(self, **changes):
        body = {'version': 1, 'status': 'done', 'frames': ['0000.png'], 'base': 'base.png', 'output': 'output.png',
                'subjects': [{'id': 1, 'kept': True, 'masks': {'0': 'm.png'}}], 'instances': [{'subject': 1, 'frame': 0}]}
        body.update(changes)
        (self.root / 'result.json').write_text(json.dumps(body), encoding='utf-8')
        return bundle.load_result(self.root)

    def test_valid_bundle_loads(self):
        loaded = self.result()
        self.assertEqual(loaded['instances'], [{'subject': 1, 'frame': 0}])
        self.assertEqual(loaded['subjects'][0]['masks'][0], (self.root / 'm.png').resolve())

    def test_paths_may_not_leave_the_bundle(self):
        for changes in ({'output': '../output.png'}, {'base': '/etc/hosts'},
                        {'subjects': [{'id': 1, 'kept': True, 'masks': {'0': '../../m.png'}}]}):
            with self.assertRaises(bundle.BundleError):
                self.result(**changes)

    def test_malformed_bundles_are_rejected_not_scored(self):
        for changes in ({'version': 2}, {'status': 'ok'}, {'instances': [{'subject': 3, 'frame': 0}]},
                        {'instances': [{'subject': 1, 'frame': 5}]}, {'transforms': {'0': [[1, 0, 0]]}},
                        {'subjects': [{'id': 1, 'kept': True, 'masks': {'9': 'm.png'}}]}):
            with self.assertRaises(bundle.BundleError):
                self.result(**changes)
        self.assertEqual(evaluate.score(self.root, self.root / 'missing')['pass'], {'failure_visible': False})

    def test_frames_are_cut_from_video_in_order_with_provenance(self):
        video = ROOT / 'tests' / 'fixtures' / 'generated-four-frames.mp4'
        record = extract_frames.extract(video, self.root / 'clip', count=3, licence='generated', url=None)
        self.assertEqual([f['video_frame'] for f in record['frames']], [0, 2, 3])
        self.assertEqual([p.name for p in bundle.frame_paths(self.root / 'clip')], ['0000.png', '0001.png', '0002.png'])
        saved = json.loads((self.root / 'clip' / 'source.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['video_sha256'], bundle.sha256(video))
        self.assertEqual(saved['frames'][1]['sha256'], bundle.sha256(self.root / 'clip' / '0001.png'))
        self.assertEqual(saved['licence'], 'generated')
        self.assertNotIn('url', saved)


if __name__ == '__main__':
    unittest.main()
