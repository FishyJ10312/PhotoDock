import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cv2
import numpy as np
from PIL import Image

import group_rescue
import vision_faces
from core import Library
from imaging import Composer, encode, linear, region_mask, validate_roi


def textured(seed, h=240, w=360):
    rng = np.random.default_rng(seed)
    base = rng.integers(40, 200, (h, w, 3), dtype=np.uint8)
    return cv2.GaussianBlur(base, (5, 5), 1.2)


class ReplaceRegionsTests(unittest.TestCase):
    def test_validate_rejects_main_frame_and_bad_items(self):
        ok = group_rescue.validate([{'roi': [.1, .1, .4, .4], 'source': 2, 'person': 0}], 3, validate_roi)
        self.assertEqual(ok[0]['source'], 2)
        for bad in ([], [{'roi': [.1, .1, .4, .4], 'source': 0}], [{'roi': [.1, .1, .4, .4], 'source': 3}],
                    [{'roi': [.1, .1, .4, .4], 'source': 1, 'extra': 1}], 'x'):
            with self.assertRaises(ValueError):
                group_rescue.validate(bad, 3, validate_roi)

    def test_local_shift_and_ring_gain_give_low_seam(self):
        scene = textured(1)
        ref = linear(scene)
        # The person moved 3 px right and the frame is 20 % darker.
        moved = np.roll(scene, 3, axis=1)
        src = linear(moved) * .8
        valid = np.ones(ref.shape[:2], bool)
        out, reports = group_rescue.replace_regions(
            ref, {1: (src, valid)}, [{'roi': [.3, .3, .7, .7], 'source': 1, 'person': 4}], .12, region_mask, encode)
        r = reports[0]
        self.assertAlmostEqual(r['local_shift_px'][0], -3, delta=.6)
        self.assertTrue(all(abs(g - 1.25) < .05 for g in r['gains']), r)
        self.assertTrue(r['seam_ok'], r)
        self.assertEqual(r['person'], 4)
        # Outside the rectangle the main frame is untouched.
        self.assertTrue(np.array_equal(encode(out)[:60], scene[:60]))

    def test_uncovered_region_is_rejected(self):
        ref = linear(textured(2))
        valid = np.ones(ref.shape[:2], bool)
        valid[100:120, 150:170] = False
        with self.assertRaisesRegex(ValueError, '第 2 张来源图未覆盖'):
            group_rescue.replace_regions(ref, {1: (ref.copy(), valid)},
                                         [{'roi': [.3, .3, .7, .7], 'source': 1}], .1, region_mask, encode)

    def test_mismatched_source_flags_seam(self):
        ref = linear(textured(3))
        other = linear(textured(99))  # unrelated content: the seam cannot match
        valid = np.ones(ref.shape[:2], bool)
        _, reports = group_rescue.replace_regions(ref, {1: (other, valid)},
                                                  [{'roi': [.3, .3, .7, .7], 'source': 1}], .15, region_mask, encode)
        self.assertFalse(reports[0]['seam_ok'])


class GroupRescueJobTests(unittest.TestCase):
    def run_job(self, lib, comp, params):
        jid = comp.submit(params)
        for _ in range(200):
            row = lib.rows('SELECT * FROM jobs WHERE id=?', (jid,))[0]
            if row['status'] in ('done', 'error'):
                return row
            time.sleep(.05)
        self.fail('job did not finish')

    def test_multi_frame_replacements_each_use_their_own_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Library(Path(tmp) / 'data')
            try:
                scene = textured(5, 240, 360)
                frames = [scene.copy() for _ in range(3)]
                # Frame 1 carries a marker on the left person, frame 2 on the right.
                frames[1][70:110, 60:110] = [250, 20, 20]
                frames[2][70:110, 250:300] = [20, 20, 250]
                for n, f in enumerate(frames):
                    p = lib.root / 'inbox' / f'{n}.png'
                    Image.fromarray(f).save(p)
                    lib.enqueue(p, p.name, 'test')
                lib.pending.join()
                ids = [a['id'] for a in lib.rows('SELECT id FROM assets ORDER BY created,rowid')]
                comp = Composer(lib)
                row = self.run_job(lib, comp, {'ids': ids, 'mode': 'portrait', 'align': False, 'feather': .05,
                                               'replacements': [
                                                   {'roi': [.1, .2, .4, .55], 'source': 1, 'person': 0},
                                                   {'roi': [.6, .2, .9, .55], 'source': 2, 'person': 1}]})
                self.assertEqual(row['status'], 'done', row['error'])
                out = np.array(Image.open(row['output']))
                self.assertGreater(int(out[90, 85, 0]), 200)
                self.assertGreater(int(out[90, 275, 2]), 200)
                self.assertLess(np.abs(out[200:].astype(int) - scene[200:]).mean(), 1.5)  # JPEG q97
                recipe = json.loads(Path(row['output']).with_suffix('.json').read_text())
                self.assertEqual([r['source'] for r in recipe['fusion_report']['replacements']], [1, 2])
                # Legacy two-photo rectangle still works; multi-frame without replacements is refused.
                row = self.run_job(lib, comp, {'ids': ids[:2], 'mode': 'portrait', 'align': False, 'roi': [.1, .2, .4, .55]})
                self.assertEqual(row['status'], 'done', row['error'])
                with self.assertRaises(ValueError):
                    comp.submit({'ids': ids, 'mode': 'portrait', 'align': False, 'roi': [.1, .2, .4, .55]})
            finally:
                lib.close()


class PlainBackdropTests(GroupRescueJobTests):
    def test_plain_backdrop_uses_local_alignment_and_skips_unused_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Library(Path(tmp) / 'data')
            try:
                face_patch = textured(7, 60, 60)
                frames = []
                for n, dx in enumerate((0, 3, 0)):
                    f = np.full((240, 360, 3), 235, np.uint8)  # studio white: nothing to align on
                    f[90:150, 150 + dx:210 + dx] = face_patch
                    if n == 1:
                        f[110:118, 165 + dx:195 + dx] = 30  # "open eyes" marker only in frame 1
                    frames.append(f)
                frames[2][0, 0] = 1  # unused frame, kept distinct for import
                for n, f in enumerate(frames):
                    p = lib.root / 'inbox' / f'{n}.png'
                    Image.fromarray(f).save(p)
                    lib.enqueue(p, p.name, 'test')
                lib.pending.join()
                ids = [a['id'] for a in lib.rows('SELECT id FROM assets ORDER BY created,rowid')]
                comp = Composer(lib)
                with mock.patch('imaging.align_to', side_effect=ValueError('有效特征不足')) as align:
                    row = self.run_job(lib, comp, {'ids': ids, 'mode': 'portrait', 'align': True, 'feather': .05,
                                                   'replacements': [{'roi': [.35, .3, .65, .7], 'source': 1, 'person': 0}]})
                self.assertEqual(row['status'], 'done', row['error'])
                self.assertEqual(align.call_count, 1, 'the unused third frame must not be aligned')
                recipe = json.loads(Path(row['output']).with_suffix('.json').read_text())
                rep = recipe['fusion_report']['replacements'][0]
                self.assertIn('global_alignment_failed', rep['review'])
                self.assertAlmostEqual(rep['local_shift_px'][0], -3, delta=.6)
                self.assertEqual(recipe['fusion_report']['needs_review'],
                                 [{'region': 0, 'person': 0, 'reasons': ['global_alignment_failed']}])
                self.assertEqual(recipe['fusion_report']['global_alignment_failed_sources'], [1])
                self.assertEqual([a.get('method') for a in recipe['alignment']], [None, 'whole-frame alignment failed; local face alignment only', 'not used as a replacement source'])
                out = np.array(Image.open(row['output']))
                self.assertLess(int(out[114, 180].mean()), 80)  # marker came across, shifted back into place
            finally:
                lib.close()

    def test_legacy_portrait_alignment_failure_suggests_turning_alignment_off(self):
        from imaging import AlignmentFramesFailed
        error = AlignmentFramesFailed([{'index': 1, 'id': 'b', 'name': 'b.jpg', 'reason': '有效特征不足'}], 2, {'mode': 'portrait'})
        self.assertIn('关闭“对齐轻微相机抖动”', str(error))
        self.assertNotIn('不足 2 张', str(error))


class AnalyseAssetsTests(unittest.TestCase):
    def test_summary_and_validation(self):
        lib = mock.Mock()
        lib.asset.side_effect = lambda aid: {'id': aid, 'path': '/x/%s.jpg' % aid}
        open_eye = {'box': [.1, .1, .2, .2], 'left_eye': .3, 'right_eye': .32, 'quality': .6}
        closed = dict(open_eye, left_eye=.05, right_eye=.06, thumb='data:image/jpeg;base64,AA')
        images = [{'width': 10, 'height': 10, 'faces': [closed, dict(open_eye, box=[.6, .1, .2, .2])]},
                  {'width': 10, 'height': 10, 'faces': [dict(open_eye, thumb='data:image/jpeg;base64,BB')]}]
        with mock.patch.object(vision_faces, 'analyse', return_value=images) as run:
            result = vision_faces.analyse_assets(lib, ['a', 'b'])
        run.assert_called_once_with(['/x/a.jpg', '/x/b.jpg'], thumbs=True)
        # Face crops come once, per person and frame, not again in the image list.
        self.assertEqual(result['people'][0]['thumbs'], {'0': 'data:image/jpeg;base64,AA', '1': 'data:image/jpeg;base64,BB'})
        self.assertEqual(result['people'][0]['candidates'], [{'frame': 1, 'eye_state': 'open', 'usable': True}])
        self.assertNotIn('_faces', result['people'][0])
        self.assertFalse(any('thumb' in f for i in result['images'] for f in i['faces']))
        self.assertEqual(result['summary'], {'faces': 2, 'closed': 1, 'replaceable': 1, 'uncertain': 0, 'no_open_source': 0})
        self.assertEqual(result['people'][0]['recommended_frame'], 1)
        self.assertEqual(result['images'][0]['faces'][0]['eye_state'], 'closed')
        self.assertTrue(result['images'][1]['faces'][0]['usable_source'])
        for bad in (['a'], ['a', 'a'], None, ['a'] * 11):
            with self.assertRaises(ValueError):
                vision_faces.analyse_assets(lib, bad)


if __name__ == '__main__':
    unittest.main()
