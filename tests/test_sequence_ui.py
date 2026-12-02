"""Time composite in the studio page: plan rules, readiness and payload, the view, and drafts end to end."""
import copy
import json
import subprocess
import unittest
from pathlib import Path

from review_workspace import validate_draft


class SequenceUiTests(unittest.TestCase):
    def run_case(self, case):
        result = subprocess.run(['node', str(Path(__file__).with_name('sequence_ui.cjs')), case],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_options_frames_and_empty_scene_photo(self): self.run_case('plan')
    def test_subjects_are_named_by_anchor_and_moments_can_be_picked(self): self.run_case('subjects')
    def test_smears_capture_order_and_thumbnail_crop(self): self.run_case('smears')
    def test_readiness_and_payload_in_the_real_studio_code(self): self.run_case('studio')
    def test_view_lists_subjects_and_moments_and_acts_on_the_plan(self): self.run_case('view')
    def test_shift_click_selects_a_run_of_photos(self): self.run_case('range')
    def test_each_photo_keeps_its_own_subjects_and_brushed_areas(self): self.run_case('pieces')
    def test_view_picks_and_brushes_photo_by_photo(self): self.run_case('pieces-view')

    def test_drafts_from_the_page_pass_the_server_and_bad_ones_do_not(self):
        drafts = json.loads(self.run_case('drafts'))
        full, long = drafts['full'], drafts['long']
        self.assertEqual(validate_draft(full), full)        # 60 frames and the empty-scene photo
        self.assertNotIn('sequence', long)
        with self.assertRaises(ValueError):                 # the other modes still stop at 30 photos
            validate_draft(long)
        long['ids'] = long['ids'][:30]
        self.assertEqual(validate_draft(long)['options']['mode'], 'long')

        def changed(**edits):
            draft = copy.deepcopy(full)
            for key, value in edits.items():
                target, _, name = key.rpartition('__')
                (draft[target] if target else draft)[name] = value
            return draft

        extra = full['ids'] + ['f' * 32]
        for draft in (changed(ids=extra),                                   # 62 photos
                      changed(options__mode='long'),                        # 61 photos outside a time composite
                      changed(sequence__count=1), changed(sequence__count=61), changed(sequence__count=5.0),
                      changed(sequence__shadows=1), changed(sequence__order='random'), changed(sequence__empty_last=None),
                      changed(sequence=None), changed(sequence={'count': 5}),
                      changed(sequence=dict(full['sequence'], keep=[]))):
            with self.subTest(draft=json.dumps(draft)[-160:]), self.assertRaises(ValueError):
                validate_draft(draft)
        with self.assertRaises(ValueError):     # time composite options on another mode
            validate_draft(dict(copy.deepcopy(long), ids=long['ids'][:5], sequence=full['sequence']))
        missing = copy.deepcopy(full)
        del missing['sequence']
        with self.assertRaises(ValueError):
            validate_draft(missing)


if __name__ == '__main__':
    unittest.main()
