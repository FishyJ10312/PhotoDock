from pathlib import Path
import subprocess
import unittest


class PreviewDraftTests(unittest.TestCase):
    def check(self, case):
        result = subprocess.run(['node', str(Path(__file__).with_name('preview_draft.cjs')), case],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Preview draft contract passed: ' + case, result.stdout)

    def test_parameter_edits_and_selection_order_do_not_relabel_old_preview(self): self.check('edit')
    def test_late_preview_acceptance_and_duplicate_submit_keep_captured_settings(self): self.check('pending')
    def test_history_and_other_latest_job_are_not_falsely_current(self): self.check('history')
    def test_effective_people_alignment_and_export_parameters_are_included(self): self.check('scope')
