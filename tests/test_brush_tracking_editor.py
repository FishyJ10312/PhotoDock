"""Real tracking editor events against generated API/image fixtures."""
from pathlib import Path
import subprocess
import unittest


class BrushTrackingEditorTests(unittest.TestCase):
    def check(self, case):
        result = subprocess.run(['node', str(Path(__file__).with_name('brush_tracking_editor.cjs')), case],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Brush tracking editor contracts passed: ' + case, result.stdout)

    def test_tracking_identity_and_source_bound_immutable_corrections(self):
        self.check('draft_identity')

    def test_main_seed_track_erase_base_zoom_confirm_payload_and_reset(self):
        self.check('track_correct_confirm')

    def test_late_post_get_selection_and_closed_editor_do_not_lose_intent(self):
        self.check('late_and_closed')

    def test_retracking_requires_explicit_discard_of_existing_corrections(self):
        self.check('existing_corrections_need_confirmation')

    def test_post_poll_and_mask_errors_preserve_seed_and_block_submission(self):
        self.check('errors_and_mask_failure')

    def test_filmstrip_navigation_safe_names_and_zoom_segments(self):
        self.check('filmstrip_and_zoom')

    def test_red_selection_above_amber_hints_and_correction_history(self):
        self.check('overlay_layering_and_corrections')
