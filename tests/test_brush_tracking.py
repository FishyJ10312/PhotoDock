"""Generated controls for source-bound propagation and review/compose safety."""
import copy
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from brush_mask import rasterize_frame, validate_brush
from brush_tracking import BrushTracker, propagate_pair
from core import Library, digest
from imaging import Composer


class PairPropagationTests(unittest.TestCase):
    def test_actual_flow_moves_selection_instead_of_copying_main_coordinates(self):
        rng = np.random.default_rng(5)
        a = np.full((192, 320, 3), 140, np.uint8)
        a += rng.integers(0, 45, (192, 320, 1), np.uint8)
        b = a.copy()
        moving = rng.integers(0, 200, (80, 70, 3), np.uint8)
        a[55:135, 50:120] = moving
        b[55:135, 62:132] = moving
        mask = np.zeros(a.shape[:2], bool); mask[55:135, 50:120] = True
        expected = np.zeros_like(mask); expected[55:135, 62:132] = True
        result, uncertain, report = propagate_pair(a, b, mask)
        self.assertGreater((result & expected).sum() / (result | expected).sum(), .9)
        self.assertEqual(result[:, 50:60].sum(), 0)
        self.assertFalse((result & uncertain).any())
        self.assertTrue(report['review_required'])

    def test_unreliable_observation_remains_amber_not_exclusion(self):
        a = np.zeros((80, 120, 3), np.uint8)
        b = np.full_like(a, 255)
        mask = np.zeros(a.shape[:2], bool); mask[20:40, 30:60] = True
        result, uncertain, report = propagate_pair(a, b, mask)
        self.assertFalse(result.any())
        self.assertTrue(uncertain.any())
        self.assertFalse(report['uncertain_pixels_used_for_removal'])

    def test_native_single_pixel_wheel_frame_survives_low_resolution_flow_grid(self):
        a = np.zeros((100, 4000, 3), np.uint8)
        mask = np.zeros(a.shape[:2], bool); mask[10:90, 2001] = True
        class IdentityFlow:
            def calc(self, first, second, initial):
                return np.zeros((*first.shape, 2), np.float32)
        with patch('brush_tracking.cv2.DISOpticalFlow_create', return_value=IdentityFlow()):
            result, uncertain, report = propagate_pair(a, a, mask)
        np.testing.assert_array_equal(result, mask)
        self.assertFalse(uncertain.any())
        self.assertEqual(report['flow_width'], 1600)
        self.assertEqual(report['mask_width'], 4000)

    def test_uncertain_path_does_not_regain_trust_on_later_identity_pair(self):
        a = np.zeros((80, 120, 3), np.uint8)
        known = np.zeros(a.shape[:2], bool)
        uncertain = known.copy(); uncertain[20:40, 30:60] = True
        result, following, _ = propagate_pair(a, a, known, uncertain)
        self.assertFalse(result.any())
        np.testing.assert_array_equal(following, uncertain)


class TrackingLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='photodock-track-generated-')
        self.lib = Library(Path(self.temp.name) / 'data')
        self.composer = Composer(self.lib)
        self.tracker = self.composer.tracker
        rng = np.random.default_rng(6)
        for i in range(5):
            pixels = rng.integers(60, 180, (80, 120, 3), np.uint8)
            p = self.lib.root / 'inbox' / ('generated-track-%d.png' % i)
            Image.fromarray(pixels).save(p)
            self.lib.enqueue(p, p.name, 'generated tracking controls')
        self.lib.pending.join()
        self.assets = self.lib.rows('SELECT * FROM assets ORDER BY rowid')
        self.ids = [a['id'] for a in self.assets]
        self.originals = {a['path']: digest(a['path']) for a in self.assets}
        self.seed = {'version': 1, 'confirmed': True, 'reference_id': self.ids[0],
                     'selection_ids': self.ids[:], 'frames': [{'id': self.ids[0],
                        'strokes': [{'mode': 'add', 'radius': .05, 'points': [[.4, .5], [.6, .5]]}]}]}

    def tearDown(self):
        self.tracker.close()
        self.lib.close()
        for path, value in self.originals.items(): self.assertEqual(digest(path), value)
        self.temp.cleanup()

    def finish(self, record):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            state = self.tracker.state(record['id'])
            if state['status'] in ('done', 'error', 'cancelled') and not self.tracker.busy.locked(): return state
            time.sleep(.01)
        self.fail('generated tracking did not finish')

    def track(self):
        state = self.finish(self.tracker.submit({'ids': self.ids, 'remove_brush': self.seed}))
        self.assertEqual(state['status'], 'done', state['error'])
        return state

    def tracked_brush(self, state):
        return {'version': 1, 'confirmed': True, 'reference_id': self.ids[0],
                'selection_ids': self.ids[:], 'frames': [],
                'tracking': {'id': state['id'], 'seed_sha256': state['seed_sha256']}}

    def test_completed_masks_are_bound_to_exact_selection_seed_and_source_hash(self):
        state = self.track()
        reference = self.tracked_brush(state)['tracking']
        record = self.tracker.resolve(reference, self.ids)
        self.assertEqual(len(record['frames']), 5)
        with self.assertRaises(ValueError): self.tracker.resolve(reference, self.ids[::-1])
        changed = dict(reference, seed_sha256='0' * 64)
        with self.assertRaises(ValueError): self.tracker.resolve(changed, self.ids)
        self.assertNotIn('inputs', state)
        self.assertNotIn('seed_brush', state)

    def test_corrections_erase_base_and_do_not_mutate_saved_tracking(self):
        state = self.track(); brush = self.tracked_brush(state)
        record = self.tracker.resolve(brush['tracking'], self.ids)
        base = self.tracker.mask(record, self.ids[0], (80, 120))
        old = base.copy()
        brush['frames'] = [{'id': self.ids[0], 'strokes': [{'mode': 'erase', 'radius': .25, 'points': [[.5, .5]]}]}]
        normalized = validate_brush(brush, self.ids)
        corrected = rasterize_frame(normalized, self.ids[0], (80, 120), base=base)
        self.assertFalse(corrected.any())
        np.testing.assert_array_equal(base, old)
        np.testing.assert_array_equal(self.tracker.mask(record, self.ids[0], (80, 120)), old)

    def test_result_survives_service_recreation_and_mask_tamper_is_rejected(self):
        state = self.track()
        tracker = BrushTracker(self.lib)
        brush = self.tracked_brush(state)
        record = tracker.resolve(brush['tracking'], self.ids)
        self.assertEqual(tracker.state(state['id'])['status'], 'done')
        p = tracker.root / state['id'] / (self.ids[0] + '.mask.png')
        p.write_bytes(b'not a mask')
        with self.assertRaises(ValueError): tracker.mask(record, self.ids[0], (80, 120))

    def test_manifest_mutation_after_confirmation_is_rejected(self):
        state = self.track(); brush = self.tracked_brush(state)
        fingerprint = self.tracker.manifest_sha256(state['id'])
        p = self.tracker.root / state['id'] / 'result.json'
        p.write_bytes(p.read_bytes() + b' ')
        with self.assertRaises(ValueError):
            self.tracker.resolve(brush['tracking'], self.ids, expected_manifest_sha256=fingerprint)

    def test_source_bytes_changed_after_tracking_reject_before_job_creation(self):
        state = self.track(); brush = self.tracked_brush(state)
        original = Path(self.assets[1]['path'])
        content = original.read_bytes()
        changed = bytearray(content); changed[-1] ^= 1
        try:
            original.write_bytes(changed)
            with self.assertRaisesRegex(ValueError, '原片已变化'):
                self.composer.submit({'ids': self.ids[:], 'mode': 'long', 'fusion': 'clean',
                     'align': False, 'preserve_motion': True, 'remove_brush': brush})
            self.assertFalse(self.lib.rows('SELECT id FROM jobs'))
        finally:
            original.write_bytes(content)

    def test_cancel_and_registered_worker_prevent_second_concurrent_tracking(self):
        entered, release = threading.Event(), threading.Event()
        real = propagate_pair
        def block(*args):
            entered.set(); release.wait(5)
            return real(*args)
        with patch('brush_tracking.propagate_pair', side_effect=block):
            start = self.tracker.submit({'ids': self.ids, 'remove_brush': self.seed})
            self.assertTrue(entered.wait(5))
            self.assertTrue(any(k.startswith('brush-track:') for k in self.lib.task_threads))
            with self.assertRaises(ValueError): self.tracker.submit({'ids': self.ids, 'remove_brush': self.seed})
            with self.assertRaisesRegex(ValueError, '合成或画笔追踪'):
                self.composer.submit({'ids': self.ids, 'mode': 'long', 'fusion': 'clean',
                          'align': False, 'preserve_motion': True, 'remove_brush': self.seed})
            self.assertFalse(self.lib.rows('SELECT id FROM jobs'))
            self.tracker.cancel(start['id']); release.set()
            state = self.finish(start)
        self.assertEqual(state['status'], 'cancelled')
        with self.assertRaises(ValueError):
            self.tracker.resolve(self.tracked_brush(state)['tracking'], self.ids)

    def test_active_composition_atomically_rejects_tracking_without_new_cache(self):
        entered, release = threading.Event(), threading.Event()
        original = self.composer._run
        def block(*args):
            entered.set(); release.wait(5)
            return original(*args)
        self.assertIs(self.composer.busy, self.tracker.busy)
        with patch.object(self.composer, '_run', side_effect=block):
            jid = self.composer.submit({'ids': self.ids, 'mode': 'long', 'fusion': 'clean',
                          'align': False, 'preserve_motion': True, 'remove_brush': self.seed})
            self.assertTrue(entered.wait(5))
            with self.assertRaisesRegex(ValueError, '合成或画笔追踪'):
                self.tracker.submit({'ids': self.ids, 'remove_brush': self.seed})
            self.assertFalse(self.tracker.root.exists())
            release.set()
        deadline = time.monotonic() + 15
        while self.composer.busy.locked() and time.monotonic() < deadline: time.sleep(.01)
        self.assertEqual(self.lib.rows('SELECT status FROM jobs WHERE id=?', (jid,))[0]['status'], 'done')

    def test_many_terminal_drafts_do_not_block_new_work_and_old_done_mask_reloads(self):
        old = self.track()
        for index in range(40):
            tid = '%032x' % index
            (self.tracker.root / tid).mkdir()
            self.tracker.states[tid] = {'id': tid, 'status': 'cancelled', 'error': 'generated terminal fixture'}
        self.tracker._trim_states()
        self.assertLessEqual(len(self.tracker.states), 32)
        self.assertNotIn(old['id'], self.tracker.states)
        self.assertEqual(self.tracker.state(old['id'])['status'], 'done')
        self.assertLessEqual(len(self.tracker.states), 32)
        self.assertEqual(self.track()['status'], 'done')

    def test_seed_requires_main_only_and_no_tracking_reference(self):
        wrong = copy.deepcopy(self.seed)
        wrong['frames'][0]['id'] = self.ids[1]
        with self.assertRaises(ValueError): self.tracker.submit({'ids': self.ids, 'remove_brush': wrong})
        wrong = copy.deepcopy(self.seed); wrong['tracking'] = {'id': 'a' * 32, 'seed_sha256': 'b' * 64}
        with self.assertRaises(ValueError): self.tracker.submit({'ids': self.ids, 'remove_brush': wrong})

    def test_thin_frame_survives_preview_area_coverage(self):
        state = self.track(); reference = self.tracked_brush(state)['tracking']
        record = self.tracker.resolve(reference, self.ids)
        # Replace only our generated immutable test record with a 4000px mask.
        entry = record['frames'][0]; aid = self.ids[0]
        thin = np.zeros((2000, 4000), bool); thin[:, 2001] = True
        entry.update(width=4000, height=2000,
                     mask_sha256=self.tracker._save_mask(record['id'], aid, 'mask', thin))
        reduced = self.tracker.mask(record, aid, (700, 1400))
        self.assertTrue(reduced.any())
        self.assertEqual(np.count_nonzero(reduced.any(axis=1)), 700)

    def test_tracked_compose_preserves_snapshot_and_allows_empty_corrections(self):
        state = self.track(); brush = self.tracked_brush(state)
        jid = self.composer.submit({'ids': self.ids[:], 'mode': 'long', 'fusion': 'clean',
                    'align': False, 'preserve_motion': True, 'format': 'png', 'remove_brush': brush})
        brush['tracking']['seed_sha256'] = '0' * 64
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            row = self.lib.rows('SELECT * FROM jobs WHERE id=?', (jid,))[0]
            if row['status'] in ('done', 'error') and not self.composer.busy.locked(): break
            time.sleep(.01)
        self.assertEqual(row['status'], 'done', row['error'])
        recipe = json.loads(Path(row['output']).with_suffix('.json').read_text())
        self.assertEqual(recipe['remove_brush']['tracking']['seed_sha256'], state['seed_sha256'])
        self.assertTrue(recipe['brush_tracking_manifest_sha256'])
        self.assertFalse(recipe['fusion_report']['manual_brush']['tracking_review']['uncertain_used_for_removal'])


if __name__ == '__main__': unittest.main()
