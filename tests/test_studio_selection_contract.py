"""Independent browser-code contracts; generated state, no media or hardware."""
from pathlib import Path
import subprocess
import unittest


class StudioSelectionContractTests(unittest.TestCase):
    def check(self,case):
        result=subprocess.run(['node',str(Path(__file__).with_name('studio_selection_contract.cjs')),case],
                              capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('Independent studio selection contract passed: '+case,result.stdout)

    def test_payload_order_and_reference_region_rules(self):self.check('order_and_region')
    def test_out_of_order_reference_images_and_clear_do_not_restore_old_canvas(self):self.check('late_image')
    def test_nonreference_edits_stop_pointer_drag_and_identity_focus_survives(self):self.check('pointer_and_focus')
    def test_pending_post_locks_mutation_and_preserves_captured_payload(self):self.check('pending_ack')
    def test_acknowledged_post_allows_draft_edits_during_slow_get_without_duplicate_submit(self):self.check('slow_refresh')
    def test_failed_get_unlocks_draft_but_blocks_submission_until_service_recovers(self):self.check('failed_refresh')
    def test_old_preview_completion_does_not_restore_selection_region_or_current_label(self):self.check('late_preview')
    def test_public_payload_contains_only_ids_and_composition_fields(self):self.check('private_payload')
