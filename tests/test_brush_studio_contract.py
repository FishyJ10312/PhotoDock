"""Independent studio/brush integration checks; actual JS, generated state only."""
from pathlib import Path
import subprocess
import unittest


class BrushStudioContractTests(unittest.TestCase):
    def check(self, case):
        run = subprocess.run(['node', str(Path(__file__).with_name('brush_studio_contract.cjs')), case],
                             capture_output=True, text=True, timeout=15)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('Independent brush studio contract passed: ' + case, run.stdout)

    def test_real_confirmation_callback_submits_only_marked_source_frames(self):
        self.check('confirm_payload')

    def test_reordering_removal_readding_and_new_main_invalidate_correct_masks(self):
        self.check('selection_identity')

    def test_pending_post_locks_but_acknowledged_and_running_jobs_allow_next_draft(self):
        self.check('submission_lifecycle')

    def test_old_submit_buttons_modes_and_automatic_controls_obey_brush_state(self):
        self.check('old_buttons_and_modes')

    def test_offline_draft_changes_keep_ids_synced_and_old_preview_is_stale(self):
        self.check('offline_and_preview_identity')

    def test_real_tracking_then_erase_and_confirm_submits_immutable_token_corrections(self):
        self.check('tracking_confirm_payload')
