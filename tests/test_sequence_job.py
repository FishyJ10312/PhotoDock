"""Time composite as a real composition job: submit, preview, choose a subject, final image, refusals, stop.

Runs on drawn scenes in a generated library in a temporary folder; no real
photograph and no existing library is touched.
"""
import hashlib
import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'qa' / 'v0700-sequence')]
import synthetic
from core import Library, digest
from imaging import Composer, read_rgb
from job_history import public_jobs


class SequenceJobs(unittest.TestCase):
    kind, count, size = 'passerby', 24, (240, 384)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = Library(Path(self.tmp.name) / 'library')
        self.comp = Composer(self.lib)
        self.scene = synthetic.make(self.kind, seed=3, size=self.size, count=self.count)
        self.hashes = {}
        self.ids = [self.add('frame-%02d' % index, frame) for index, frame in enumerate(self.scene['frames'])]
        self.settings_sha, self.state = digest(self.lib.config_path), self.state_hash()

    def add(self, name, pixels):
        path = Path(self.tmp.name) / (name + '.png')
        Image.fromarray(pixels).save(path)
        self.hashes[str(path)] = digest(path)
        self.lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,backup) VALUES(?,?,?,?,?,?,?,?,?,?)',
                         (name, digest(path), path.name, str(path), path.stat().st_size, '', '',
                          'generated time composite control', 'photo', 'disabled'))
        if hasattr(self, 'state'):      # a photo added by the test itself is part of the starting point
            self.state = self.state_hash()
        return name

    def state_hash(self):
        connection = sqlite3.connect((self.lib.root / 'library.sqlite3').as_uri() + '?mode=ro', uri=True)
        try:
            names = [r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
                     if r[0] not in ('jobs', 'events', 'sqlite_sequence')]
            rows = {name: [list(r) for r in connection.execute('SELECT * FROM "' + name + '" ORDER BY rowid')]
                    for name in sorted(names)}
            return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
        finally:
            connection.close()

    def tearDown(self):
        self.lib.close(timeout=20)
        try:
            # Originals, settings and everything but the job list are as they were.
            self.assertEqual({path: digest(path) for path in self.hashes}, self.hashes)
            self.assertEqual(digest(self.lib.config_path), self.settings_sha)
            self.assertEqual(self.state_hash(), self.state)
            self.assertEqual([p.name for p in (self.lib.root / 'exports').glob('.stack-*')], [])
        finally:
            self.tmp.cleanup()

    def submit(self, sequence=None, **options):
        body = dict(dict(ids=self.ids, mode='sequence', align=False, format='png'), **options)
        if sequence is not None:
            body['sequence'] = sequence
        return self.comp.submit(body)

    def finished(self, jid):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            row = self.lib.rows('SELECT * FROM jobs WHERE id=?', (jid,))[0]
            if row['status'] in ('cancelled', 'done', 'error', 'interrupted') and not self.comp.busy.locked():
                return row
            time.sleep(.02)
        self.fail('the time composite did not finish')

    def done(self, sequence=None, **options):
        row = self.finished(self.submit(sequence, **options))
        self.assertEqual((row['status'], row['error']), ('done', ''))
        recipe = json.loads(Path(row['output']).with_suffix('.json').read_text(encoding='utf-8'))
        return row, recipe, np.asarray(Image.open(row['output']).convert('RGB')).astype(np.int16)

    def refused(self, sequence=None, **options):
        row = self.finished(self.submit(sequence, **options))
        self.assertEqual((row['status'], row['output']), ('error', ''))
        self.assertEqual(list((self.lib.root / 'exports').iterdir()), [])
        return row

    def label(self, frame, which):
        return self.scene['labels'][frame] == which

    def shows(self, output, frame, which):
        """Share of that subject's pixels in that frame that the output shows as the frame had them."""
        where = self.label(frame, which)
        close = np.abs(output - self.scene['frames'][frame].astype(np.int16)).max(axis=-1) <= 24
        return float(close[where].mean())

    def empty_at(self, output, frame, which):
        where = self.label(frame, which)
        close = np.abs(output - self.scene['clean'].astype(np.int16)).max(axis=-1) <= 24
        return float(close[where].mean())


class PreviewAndFinal(SequenceJobs):
    def test_preview_lists_the_subjects_and_keeps_the_most_prominent(self):
        row, recipe, output = self.done(preview=True)
        self.assertTrue(row['output'].endswith('.jpg'))
        report = recipe['fusion_report']
        self.assertEqual((recipe['mode'], recipe['preview'], report['kept']), ('sequence', True, [1]))
        self.assertEqual(report['subjects_found'], 2)
        for listed, which in zip(report['subjects'], (synthetic.MAIN, synthetic.OTHER)):
            frame, (x, y) = listed['anchor']['frame'], listed['anchor']['point']
            height, width = self.size
            self.assertTrue(self.label(frame, which)[round(y * (height - 1)), round(x * (width - 1))])
            self.assertEqual(sorted(listed['boxes']), sorted(str(f) for f in listed['frames']))
        moments = report['moments']['frames']
        self.assertEqual((len(moments), report['moments']['requested']), (5, 5))
        self.assertEqual(report['render']['inpainting'], False)
        for frame in moments:
            self.assertGreaterEqual(self.shows(output, frame, synthetic.MAIN), .9)
            self.assertGreaterEqual(self.empty_at(output, frame, synthetic.OTHER), .95)    # the passer-by is gone
        self.assertEqual(public_jobs([dict(row)])[0]['mode'], 'sequence')

    def test_final_keeps_the_subject_named_by_its_anchor(self):
        _, preview, _ = self.done(preview=True)
        other = preview['fusion_report']['subjects'][1]['anchor']
        row, recipe, output = self.done({'keep': [other], 'count': 3})
        self.assertTrue(row['output'].endswith('.png'))
        report = recipe['fusion_report']
        self.assertEqual((report['kept'], len(report['moments']['frames'])), ([2], 3))
        for frame in report['moments']['frames']:
            self.assertGreaterEqual(self.shows(output, frame, synthetic.OTHER), .9)
        self.assertGreaterEqual(self.empty_at(output, 12, synthetic.MAIN), .95)
        self.assertEqual(recipe['sequence']['keep'], [other])
        self.assertEqual([entry['id'] for entry in recipe['inputs']], self.ids)

    def test_both_subjects_and_chosen_moments(self):
        _, preview, _ = self.done(preview=True)
        anchors = [listed['anchor'] for listed in preview['fusion_report']['subjects']]
        _, recipe, output = self.done({'keep': anchors, 'moments': [20, 3, 12], 'order': 'earlier'})
        report = recipe['fusion_report']
        self.assertEqual((report['kept'], report['moments']['frames'], report['moments']['requested']),
                         ([1, 2], [3, 12, 20], None))
        self.assertEqual(report['render']['order'], 'earlier_on_top')
        for frame in (3, 12, 20):
            self.assertGreaterEqual(self.shows(output, frame, synthetic.MAIN), .9)
            self.assertGreaterEqual(self.shows(output, frame, synthetic.OTHER), .9)

    def test_smear_names_the_subject_to_keep(self):
        ys, xs = np.nonzero(self.label(7, synthetic.OTHER))
        height, width = self.size
        stroke = {'frame': 7, 'radius': .01,
                  'points': [[float(xs.mean()) / (width - 1), float(y) / (height - 1)] for y in (ys.min(), ys.max())]}
        _, recipe, output = self.done({'strokes': [stroke]})
        report = recipe['fusion_report']
        self.assertEqual((report['smeared'], report['kept']), ([2], [2]))
        for frame in report['moments']['frames']:
            self.assertGreaterEqual(self.shows(output, frame, synthetic.OTHER), .9)

    def test_smear_on_plain_background_and_a_stale_anchor_are_refused_with_advice(self):
        row = self.refused({'strokes': [{'frame': 3, 'radius': .01, 'points': [[.02, .5], [.1, .5]]}]})
        self.assertIn('涂抹', row['error'])
        self.assertEqual(public_jobs([dict(row)])[0]['refusal'], 'stroke_empty')
        row = self.refused({'keep': [{'frame': 3, 'point': [.02, .5]}]})
        self.assertIn('重新生成预览', row['error'])

    def test_a_chosen_moment_without_the_subject_is_refused(self):
        rng = np.random.default_rng(1)
        blank = [np.clip(self.scene['clean'] + rng.normal(0, 2, self.size + (3,)), 0, 255).round().astype(np.uint8)
                 for _ in range(6)]
        self.ids = [self.add('blank-%d' % index, frame) for index, frame in enumerate(blank)] + self.ids[6:]
        row = self.refused({'moments': [2, 12, 20]})
        self.assertIn('第 3 张', row['error'])

    def test_alignment_and_sixteen_bit_output(self):
        row, recipe, _ = self.done(align=True, format='tiff16')
        self.assertTrue(row['output'].endswith('.tif'))
        self.assertTrue(Path(row['output']).with_name(row['id'] + '.display.jpg').is_file())
        self.assertEqual((recipe['output_bits'], recipe['full_size'], recipe['width'], recipe['height']),
                         (16, True, self.size[1], self.size[0]))
        self.assertEqual(len(recipe['transforms']), self.count)
        self.assertIsNone(recipe['transforms'][0])
        # A tripod sequence: every frame is placed, within the aligner's own error on a drawing this small
        # with a mover in it (measured up to 0.8 px here).
        for matrix in recipe['transforms'][1:]:
            self.assertLess(np.abs(np.asarray(matrix)[:2] - [[1, 0, 0], [0, 1, 0]]).max(), 1.5)
        display = np.asarray(Image.open(Path(row['output']).with_name(row['id'] + '.display.jpg')).convert('RGB')).astype(np.int16)
        for frame in recipe['fusion_report']['moments']['frames']:
            self.assertGreaterEqual(self.shows(display, frame, synthetic.MAIN), .85)

    def test_same_choices_give_the_same_image(self):
        first, second = self.done({'count': 4}), self.done({'count': 4})
        self.assertTrue(np.array_equal(first[2], second[2]))
        self.assertEqual(first[1]['fusion_report'], second[1]['fusion_report'])


class PhotoByPhoto(SequenceJobs):
    """The photographer picks, photo by photo, what goes into the image."""

    def anchors(self):
        _, preview, _ = self.done(preview=True)
        return [listed['anchor'] for listed in preview['fusion_report']['subjects']]

    def line(self, frame, which, radius=.006):
        """A short rough stroke down the middle of that subject in that frame, in 0–1 of the image."""
        ys, xs = np.nonzero(self.label(frame, which))
        height, width = self.size
        x = float(np.median(xs)) / (width - 1)
        return {'frame': frame, 'radius': radius, 'erase': False,
                'points': [[x, float(y) / (height - 1)] for y in (np.percentile(ys, 35), np.percentile(ys, 65))]}

    def test_each_photo_keeps_its_own_subjects(self):
        main, other = self.anchors()
        row, recipe, output = self.done({'picks': [{'subject': main, 'frames': [20, 3]},
                                                   {'subject': other, 'frames': [12, 20]}]})
        report = recipe['fusion_report']
        self.assertEqual(report['pieces'], [{'frame': 3, 'subjects': [1], 'painted': 0, 'erased': 0},
                                            {'frame': 12, 'subjects': [2], 'painted': 0, 'erased': 0},
                                            {'frame': 20, 'subjects': [1, 2], 'painted': 0, 'erased': 0}])
        self.assertEqual((report['kept'], report['moments']['frames'], report['moments']['requested']),
                         ([1, 2], [3, 12, 20], None))
        self.assertGreaterEqual(self.shows(output, 3, synthetic.MAIN), .9)
        self.assertGreaterEqual(self.shows(output, 20, synthetic.MAIN), .9)
        self.assertGreaterEqual(self.shows(output, 12, synthetic.OTHER), .9)
        self.assertGreaterEqual(self.shows(output, 20, synthetic.OTHER), .9)
        # What was not picked on a photo is not in the image.
        self.assertGreaterEqual(self.empty_at(output, 3, synthetic.OTHER), .95)
        self.assertGreaterEqual(self.empty_at(output, 12, synthetic.MAIN), .95)
        self.assertEqual(recipe['sequence']['picks'][0]['frames'], [3, 20])

    def test_a_rough_stroke_brings_the_whole_subject_of_that_photo_only(self):
        main, _ = self.anchors()
        stroke = self.line(7, synthetic.OTHER)
        _, recipe, output = self.done({'picks': [{'subject': main, 'frames': [3]}], 'paint': [stroke]})
        report = recipe['fusion_report']
        self.assertEqual(report['pieces'], [{'frame': 3, 'subjects': [1], 'painted': 0, 'erased': 0},
                                            {'frame': 7, 'subjects': [], 'painted': 1, 'erased': 0}])
        self.assertGreaterEqual(self.shows(output, 7, synthetic.OTHER), .9)
        self.assertGreaterEqual(self.empty_at(output, 7, synthetic.MAIN), .95)
        self.assertGreaterEqual(self.empty_at(output, 3, synthetic.OTHER), .95)
        # Painting alone, without any pick, is a choice too.
        _, recipe, output = self.done({'paint': [stroke]})
        self.assertEqual((recipe['fusion_report']['moments']['frames'], recipe['fusion_report']['kept']), ([7], []))
        self.assertGreaterEqual(self.shows(output, 7, synthetic.OTHER), .9)

    def test_painting_on_plain_background_pastes_that_area_of_that_photo(self):
        main, _ = self.anchors()
        _, recipe, _ = self.done({'picks': [{'subject': main, 'frames': [3]}],
                                  'paint': [{'frame': 9, 'radius': .02, 'erase': False, 'points': [[.03, .9]]}]})
        self.assertEqual(recipe['fusion_report']['pieces'][1], {'frame': 9, 'subjects': [], 'painted': 1, 'erased': 0})

    def test_erasing_takes_a_subject_out_of_one_photo(self):
        main, _ = self.anchors()
        ys, xs = np.nonzero(self.label(20, synthetic.MAIN))
        height, width = self.size
        cover = {'frame': 20, 'radius': .12, 'erase': True,
                 'points': [[float(xs.mean()) / (width - 1), float(ys.mean()) / (height - 1)]]}
        _, recipe, output = self.done({'picks': [{'subject': main, 'frames': [3, 20]}], 'paint': [cover]})
        self.assertEqual(recipe['fusion_report']['moments']['frames'], [3])
        self.assertGreaterEqual(self.empty_at(output, 20, synthetic.MAIN), .95)
        self.assertGreaterEqual(self.shows(output, 3, synthetic.MAIN), .9)
        row = self.finished(self.submit({'picks': [{'subject': main, 'frames': [20]}], 'paint': [cover]}))
        self.assertEqual((row['status'], row['output']), ('error', ''))
        self.assertIn('擦掉', row['error'])

    def test_a_stale_pick_is_refused_with_advice(self):
        row = self.refused({'picks': [{'subject': {'frame': 3, 'point': [.02, .5]}, 'frames': [3]}]})
        self.assertIn('重新生成预览', row['error'])

    def test_choices_that_cannot_be_combined_are_rejected_at_submit(self):
        main = {'frame': 3, 'point': [.2, .5]}
        stroke = {'frame': 0, 'points': [[.5, .5]], 'radius': .01, 'erase': False}
        cases = [({'picks': [{'subject': main, 'frames': [3]}], 'keep': [main]}, '只用其中一种'),
                 ({'paint': [stroke], 'moments': [1, 2]}, '只用其中一种'),
                 ({'picks': [{'subject': main, 'frames': []}]}, '1 张以上'),
                 ({'picks': [{'subject': main, 'frames': [3, 3]}]}, '不重复'),
                 ({'picks': [{'subject': main, 'frames': [24]}]}, '不在所选连拍'),
                 ({'picks': [{'subject': main}]}, '逐张挑选'),
                 ({'picks': []}, '至少在一张'),
                 ({'paint': [dict(stroke, erase='yes')]}, '逐张涂抹'),
                 ({'paint': [dict(stroke, radius=.5)]}, '笔刷'),
                 ({'paint': [stroke] * 65}, '逐张涂抹')]
        for sequence, expected in cases:
            with self.subTest(sequence=sequence), self.assertRaises(ValueError) as refusal:
                self.submit(sequence)
            self.assertIn(expected, str(refusal.exception))
        self.assertEqual(self.lib.rows('SELECT id FROM jobs'), [])


class EmptyScene(SequenceJobs):
    kind = 'inplace'

    def test_jump_on_the_spot_is_refused_until_an_empty_shot_is_given(self):
        row = self.refused()
        self.assertIn('空场', row['error'])
        self.assertIn(public_jobs([dict(row)])[0]['refusal'], ('little_motion', 'no_subject'))
        empty = self.add('empty', self.scene['clean'])
        _, recipe, output = self.done({'empty': empty})
        report = recipe['fusion_report']
        self.assertTrue(report['empty_scene']['used'])
        self.assertEqual(report['warnings'], [])
        self.assertEqual(len(report['moments']['frames']), 2)       # on the ground and in the air
        for frame in report['moments']['frames']:
            self.assertGreaterEqual(self.shows(output, frame, synthetic.MAIN), .9)
        self.assertEqual(recipe['empty_input']['id'], empty)

    def test_empty_shot_of_another_view_is_reported_and_not_used(self):
        other = synthetic.make('single', seed=11, size=self.size, count=5)['clean']
        row = self.refused({'empty': self.add('elsewhere', other)})
        self.assertIn('空场', row['error'])


class Refusals(SequenceJobs):
    kind = 'pan'

    def test_panning_is_refused_with_the_reason(self):
        row = self.refused(preview=True)
        self.assertIn('固定机位', row['error'])
        self.assertEqual(public_jobs([dict(row)])[0]['refusal'], 'camera_moving')
        self.assertEqual(self.comp.job_controls(), {})

    def test_requests_that_cannot_run_are_rejected_before_any_job_exists(self):
        small = self.add('small', self.scene['frames'][0][:120])
        cases = [(dict(ids=self.ids[:4]), '5–60'),
                 (dict(ids=self.ids + ['x%d' % n for n in range(37)]), '5–60'),
                 (dict(ids=self.ids[:5] + self.ids[:1]), '不重复'),
                 (dict(ids=self.ids[:5] + [small]), '尺寸'),
                 (dict(ids=self.ids[:5] + ['missing']), '照片不存在'),
                 (dict(fusion='clean'), 'fusion'),
                 (dict(format='gif'), '导出格式'),
                 (dict(align='yes'), '布尔'),
                 (dict(sequence={'colour': 1}), '选项无效'),
                 (dict(sequence={'count': 1}), '瞬间数量'),
                 (dict(sequence={'count': 61}), '瞬间数量'),
                 (dict(sequence={'shadows': 1}), '影子'),
                 (dict(sequence={'order': 'random'}), '顺序'),
                 (dict(sequence={'empty': self.ids[0]}), '空场'),
                 (dict(sequence={'empty': small}), '尺寸'),
                 (dict(sequence={'keep': []}), '保留'),
                 (dict(sequence={'keep': [{'frame': 24, 'point': [.5, .5]}]}), '不在所选连拍'),
                 (dict(sequence={'keep': [{'frame': 0, 'point': [.5, 1.5]}]}), '坐标'),
                 (dict(sequence={'strokes': [{'frame': 0, 'points': [], 'radius': .01}]}), '涂抹'),
                 (dict(sequence={'strokes': [{'frame': 0, 'points': [[.5, .5]], 'radius': 2}]}), '笔刷'),
                 (dict(sequence={'moments': [1, 1]}), '不重复'),
                 (dict(sequence={'moments': [1, 99]}), '不在所选连拍')]
        for options, expected in cases:
            with self.subTest(options=options), self.assertRaises(ValueError) as refusal:
                self.comp.submit(dict(dict(ids=self.ids, mode='sequence', align=False, format='png'), **options))
            self.assertIn(expected, str(refusal.exception))
        self.assertEqual(self.lib.rows('SELECT id FROM jobs'), [])
        self.assertFalse(self.comp.busy.locked())

    def test_original_changed_after_submit_stops_the_job(self):
        jid = None
        entered, release = threading.Event(), threading.Event()

        def held(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(10))
            return read_rgb(*args, **kwargs)

        path = Path(self.tmp.name) / 'frame-03.png'
        original = path.read_bytes()
        try:
            with patch('imaging.read_rgb', side_effect=held):
                jid = self.submit()
                self.assertTrue(entered.wait(5))
                Image.fromarray(self.scene['frames'][4]).save(path)
                release.set()
                row = self.finished(jid)
        finally:
            release.set()
            path.write_bytes(original)
        self.assertEqual(row['status'], 'error')
        self.assertIn('原片内容已变化', row['error'])


class Stopping(SequenceJobs):
    kind = 'single'

    def test_stop_releases_everything_and_the_next_job_runs(self):
        entered, release = threading.Event(), threading.Event()

        def held(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(10))
            return read_rgb(*args, **kwargs)

        try:
            with patch('imaging.read_rgb', side_effect=held):
                jid = self.submit()
                self.assertTrue(entered.wait(5))
                with self.assertRaises(ValueError):     # one composition at a time
                    self.submit()
                self.assertTrue(self.comp.cancel(jid)['accepted'])
                release.set()
                row = self.finished(jid)
        finally:
            release.set()
        self.assertEqual((row['status'], row['output']), ('cancelled', ''))
        self.assertEqual(list((self.lib.root / 'exports').iterdir()), [])
        self.assertEqual(self.comp.job_controls(), {})
        self.done(preview=True)

    def test_long_exposure_still_runs_and_unknown_modes_are_rejected(self):
        jid = self.comp.submit(dict(ids=self.ids[:5], mode='long', align=False, format='png', fusion='clean'))
        self.assertEqual(self.finished(jid)['status'], 'done')
        with self.assertRaises(ValueError):
            self.comp.submit(dict(ids=self.ids[:5], mode='timelapse', align=False))


class LargerThanTheAnalysis(SequenceJobs):
    size = (480, 768)

    def test_anchor_from_the_small_preview_names_the_subject_in_the_full_size_image(self):
        # The same relation as a 1600 px preview and a 4000 px or full-size image, at a size a test can afford.
        with patch('sequence_composite.ANALYSIS_SIDE', 384), patch('sequence_job.PREVIEW_SIDE', 384):
            _, preview, small = self.done(preview=True)
            self.assertEqual((preview['width'], preview['height'], small.shape), (384, 240, (240, 384, 3)))
            self.assertEqual(preview['fusion_report']['analysis']['analysis_size'], [384, 240])
            other = preview['fusion_report']['subjects'][1]['anchor']
            _, recipe, output = self.done({'keep': [other]})
        report = recipe['fusion_report']
        self.assertEqual((recipe['width'], recipe['height'], report['kept']), (768, 480, [2]))
        self.assertEqual(report['analysis']['analysis_size'], [384, 240])
        for frame in report['moments']['frames']:
            self.assertGreaterEqual(self.shows(output, frame, synthetic.OTHER), .9)
        self.assertGreaterEqual(self.empty_at(output, 12, synthetic.MAIN), .95)


class FramesThatDoNotAlign(SequenceJobs):
    kind = 'single'

    def test_every_frame_that_cannot_be_aligned_is_named(self):
        flat = np.full(self.size + (3,), 128, np.uint8)
        for position in (5, 9):
            flat[0, 0, 0] = position
            self.ids[position] = self.add('flat-%d' % position, flat)
        row = self.refused(align=True)
        self.assertIn('第 6 张（flat-5.png）、第 10 张（flat-9.png）', row['error'])
        self.assertIn('固定机位', row['error'])


class SixtyFrames(SequenceJobs):
    kind, count, size = 'single', 60, (160, 256)

    def test_sixty_frames_are_accepted(self):
        _, recipe, output = self.done({'count': 6})
        report = recipe['fusion_report']
        self.assertEqual(report['analysis']['frames_used'], 60)
        self.assertEqual(len(report['moments']['frames']), 6)
        for frame in report['moments']['frames']:
            self.assertGreaterEqual(self.shows(output, frame, synthetic.MAIN), .9)


if __name__ == '__main__':
    unittest.main()
